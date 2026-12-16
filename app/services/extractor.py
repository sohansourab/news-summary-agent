import asyncio
import logging
import re
import httpx
import pymupdf
import trafilatura

logger = logging.getLogger("news_summary_agent.extractor")
MAX_REMOTE_PDF_BYTES = 20 * 1024 * 1024
_ARXIV_ABS_RE = re.compile(r"^https?://(?:www\.)?arxiv\.org/abs/([^?#]+)", re.IGNORECASE)


def _normalize_url(url: str) -> str:
    match = _ARXIV_ABS_RE.match(url.strip())
    if match:
        paper_id = match.group(1).removesuffix(".pdf")
        return f"https://arxiv.org/pdf/{paper_id}.pdf"
    return url.strip()


def _extract_pdf_bytes_sync(pdf_bytes: bytes) -> str:
    pages: list[str] = []
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        for page in doc:
            text = page.get_text("text", sort=True).strip()
            if text:
                pages.append(text)
    return "\n\n".join(pages).strip()


def _extract_pdf_sync(file_path: str) -> str:
    with open(file_path, "rb") as f:
        return _extract_pdf_bytes_sync(f.read())


def _extract_url_sync(url: str) -> str:
    target_url = _normalize_url(url)
    headers = {"User-Agent": "Mozilla/5.0 (compatible; ResearchSummaryBot/1.0)"}

    with httpx.Client(follow_redirects=True, timeout=25.0, headers=headers) as client:
        resp = client.get(target_url)
        resp.raise_for_status()

        content_type = resp.headers.get("content-type", "").lower()
        is_pdf = "application/pdf" in content_type or target_url.lower().endswith(".pdf")

        if is_pdf:
            if len(resp.content) > MAX_REMOTE_PDF_BYTES:
                raise ValueError("Remote PDF exceeds the 20 MB limit.")
            text = _extract_pdf_bytes_sync(resp.content)
            if not text:
                raise ValueError("This PDF contains no selectable text (it appears to be a scanned image).")
            return text

        html_body = resp.text

    text = trafilatura.extract(
        html_body,
        include_comments=False,
        include_tables=True,
        favor_recall=True,
    )
    if not text or len(text.strip()) < 100:
        raise ValueError(
            "Could not extract readable text from that link (it may be behind a login/paywall or require downloading the PDF first)."
        )
    return text.strip()


async def extract_pdf(file_path: str) -> str:
    logger.info(f"Extracting text from PDF: {file_path}")
    return await asyncio.to_thread(_extract_pdf_sync, file_path)


async def extract_url(url: str) -> str:
    logger.info(f"Fetching and parsing URL: {url}")
    return await asyncio.to_thread(_extract_url_sync, url)
