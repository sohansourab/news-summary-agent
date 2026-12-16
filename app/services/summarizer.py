import asyncio
import logging
import httpx
from google import genai
from google.genai import errors, types
from app.core.config import get_settings

logger = logging.getLogger("news_summary_agent.summarizer")

SUMMARY_SYSTEM_PROMPT = """
You are a sharp technical research assistant. Distill the provided paper or tech article into scannable mobile notes.
Use ONLY valid Telegram HTML tags: <b>bold</b>, <i>italic</i>, and <code>code</code>.
NEVER use Markdown (*, #, ```), NEVER use <ul>/<li>/<p> tags, and use literal UTF-8 symbols (like ₹, $) instead of HTML entities.

Follow this exact structure:
<b>📌 TL;DR</b>
(2 crisp sentences summarizing the core point)

<b>🧩 Problem & Approach</b>
• (2-3 concise bullets on what problem is solved and how)

<b>🔑 Key Findings</b>
• (3-5 concise bullets with concrete metrics, architectures, or takeaways)

<b>⚡ Why It Matters</b>
(1-2 sentences on practical impact)
""".strip()

MAP_SYSTEM_PROMPT = (
    "Extract dense technical facts, equations, architectures, and metrics from this section "
    "as plain bullet points. Be concise and preserve exact numbers."
)

QA_SYSTEM_PROMPT = (
    "Answer the user's question concisely using ONLY the provided document context. "
    "Format using ONLY valid Telegram HTML tags (<b>, <i>, <code>) and plain '•' bullets. "
    "NEVER use Markdown (*, #), NEVER use <ul>, <li>, <p>, or <br> tags, "
    "and write literal symbols (₹, $, <, >) directly without HTML entities."
)


class SummarizerService:
    def __init__(self) -> None:
        settings = get_settings()
        self.client = genai.Client(api_key=settings.GEMINI_API_KEY)
        self.model_chain = [settings.GEMINI_MODEL, "gemini-3.5-flash-lite"]
        self.groq_api_key = settings.GROQ_API_KEY
        self.groq_model = settings.GROQ_MODEL

    async def _call_groq_fallback(self, prompt: str, system_instruction: str) -> str:
        async with httpx.AsyncClient(timeout=45.0) as http:
            resp = await http.post(
                "[https://api.groq.com/openai/v1/chat/completions](https://api.groq.com/openai/v1/chat/completions)",
                headers={"Authorization": f"Bearer {self.groq_api_key}"},
                json={
                    "model": self.groq_model,
                    "messages": [
                        {"role": "system", "content": system_instruction},
                        {"role": "user", "content": prompt[:90_000]},
                    ],
                    "temperature": 0.2,
                },
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"].strip()

    async def _call_llm(self, prompt: str, system_instruction: str) -> str:
        last_err: Exception | None = None

        for model_name in self.model_chain:
            for attempt in range(2):
                try:
                    response = await self.client.aio.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            system_instruction=system_instruction,
                            temperature=0.2,
                        ),
                    )
                    return (response.text or "").strip()
                except errors.APIError as exc:
                    last_err = exc
                    if exc.code in (404, 429, 500, 502, 503, 504):
                        wait = 2 ** attempt
                        logger.warning(
                            f"Gemini {model_name} returned {exc.code} (attempt {attempt + 1}); retrying in {wait}s"
                        )
                        await asyncio.sleep(wait)
                        continue
                    raise
                except httpx.TransportError as exc:
                    last_err = exc
                    wait = 2 ** attempt
                    logger.warning(
                        f"Network error calling {model_name} ({type(exc).__name__}); retrying in {wait}s"
                    )
                    await asyncio.sleep(wait)

        if self.groq_api_key:
            for attempt in range(2):
                try:
                    logger.warning("Gemini unavailable; falling back to Groq")
                    return await self._call_groq_fallback(prompt, system_instruction)
                except (httpx.HTTPError, httpx.TransportError) as exc:
                    last_err = exc
                    await asyncio.sleep(2 ** attempt)

        raise RuntimeError(f"All AI providers temporarily unreachable: {last_err}")

    async def summarize(
        self,
        raw_text: str,
        focus_instruction: str | None = None,
        chunk_size: int = 100_000,
    ) -> str:
        focus = f"\nFocus specifically on: {focus_instruction.strip()}" if focus_instruction else ""

        if len(raw_text) <= chunk_size:
            logger.info(f"Running single-pass summary ({len(raw_text)} chars)")
            return await self._call_llm(
                f"Summarize this document.{focus}\n\n{raw_text}",
                SUMMARY_SYSTEM_PROMPT,
            )

        chunks = [raw_text[i : i + chunk_size] for i in range(0, len(raw_text), chunk_size)]
        logger.info(f"Running Map-Reduce summary across {len(chunks)} chunks")

        partial_notes = await asyncio.gather(
            *[
                self._call_llm(
                    f"Extract key details from section {idx + 1}.{focus}\n\n{chunk}",
                    MAP_SYSTEM_PROMPT,
                )
                for idx, chunk in enumerate(chunks)
            ]
        )
        merged = "\n\n---\n\n".join(partial_notes)
        return await self._call_llm(
            f"Synthesize these section notes into the final structured brief.{focus}\n\n{merged}",
            SUMMARY_SYSTEM_PROMPT,
        )

    async def answer_followup(self, document_text: str, question: str) -> str:
        logger.info("Answering follow-up question from cached document")
        prompt = f"Document context:\n{document_text[:150_000]}\n\nQuestion: {question}"
        return await self._call_llm(prompt, QA_SYSTEM_PROMPT)
