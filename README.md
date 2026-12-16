# News & Research Summary Agent

An asynchronous Telegram bot that distills research PDFs and web articles into structured, mobile-friendly notes using FastAPI, PyMuPDF, Trafilatura, and Gemini.

> [!TIP]
> **Try the Bot Live on Telegram — [@elonisalienbot](https://t.me/elonisalienbot)**
>
> 1. **Start the Session:** Tap **Start** or send `/start` to initialize your session and check your daily quota.
> 2. **Summarize a PDF or Article:**
>    * **PDF Papers & Reports:** Upload any text-based PDF (up to **20 MB**). Add a caption like `tech bites only` or `focus on methodology` to filter the summary.
>    * **Web Articles:** Paste any `https://` news or blog URL directly into the chat.
> 3. **Switch Detail Levels with One Tap:** Use the inline buttons below every summary:
>    * `⚡ 3-Bullet TL;DR` — Condenses the active document into three crisp takeaways.
>    * `🔬 Deep Dive` — Generates a technical breakdown covering architecture, metrics, and limitations.
>    * `💡 Takeaways` — Extracts five practical engineering or real-world lessons.
>    * `❓ Smart Q&A` — Suggests three key questions with concise answers.
> 4. **Ask Custom Follow-Up Questions:** Reply with any plain-text question (e.g., *"What dataset was used for evaluation?"*) to query your currently cached document.






## Architecture & Request Flow

```mermaid
flowchart LR
    U[Telegram User] -->|PDF / URL / Follow-up| TG[Telegram Bot API]
    TG -->|HTTPS POST + Secret Token| WH[FastAPI /webhook]
    WH --> H[Bot Handlers]
    H -->|Check Quota & Cache| DB[(SQLite WAL)]
    H -->|PDF Bytes| PDF[PyMuPDF Extractor]
    H -->|Article Link| URL[Trafilatura Extractor]
    PDF & URL --> LLM[Gemini 2.5 Flash + Fallback]
    LLM -->|Sanitized HTML| H
    H -->|Chunked <= 4000 chars| TG
```

### End-to-End Execution Pipeline
1. **Webhook Ingress (`app/api/webhook.py`):** FastAPI validates `X-Telegram-Bot-Api-Secret-Token` and passes the deserialized `Update` to `python-telegram-bot`.
2. **Quota & Context Gate (`app/repositories/storage.py`):** SQLite enforces per-user daily limits (bypassed for `ADMIN_USER_ID`) and stores the latest extracted document text (`last_doc`) per user.
3. **Content Extraction (`app/services/extractor.py`):**
   * **PDFs:** Extracts multi-column text in reading order via PyMuPDF (`sort=True`) up to Telegram's 20 MB limit, then deletes temporary files.
   * **URLs:** Strips navigation, ads, and boilerplate via Trafilatura.
4. **Adaptive Summarization (`app/services/summarizer.py`):**
   * **Single-Pass:** Documents under 100k characters are summarized in one async Gemini call (`gemini-2.5-flash`), incorporating any PDF caption as a focus filter.
   * **Map-Reduce:** Oversized papers split into 100k-character chunks, summarize concurrently via `asyncio.gather`, and merge into a final brief.
   * **Resilience:** Retries transient `429`/`503` spikes with exponential backoff, falling back to `gemini-2.5-flash-lite` and optionally Groq.
5. **Formatting & Delivery (`app/bot/formatter.py`):** Escapes stray `<`, `>`, and `&` symbols while preserving Telegram HTML tags (`<b>`, `<i>`, `<code>`), splitting replies cleanly at newline boundaries under 4,096 characters.

## Project Structure


```text
news-summary-agent/
├── app/
│   ├── main.py                  # FastAPI lifespan & webhook registration
│   ├── core/
│   │   ├── config.py            # Typed Pydantic environment settings
│   │   └── logging.py           # Structured stdout logging
│   ├── api/
│   │   └── webhook.py           # POST /webhook & GET /health
│   ├── bot/
│   │   ├── handlers.py          # /start, /status, PDF, URL & Q&A handlers
│   │   └── formatter.py         # Telegram HTML sanitizer & message chunker
│   ├── services/
│   │   ├── extractor.py         # Async PyMuPDF & Trafilatura wrappers
│   │   └── summarizer.py        # Gemini single-pass, Map-Reduce & fallback
│   └── repositories/
│       └── storage.py           # Async SQLite quota & context store
├── tests/                       # Pytest unit & webhook integration tests
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```



## System Architecture

![System Architecture](https://github.com/sohansourab/news-summary-agent/blob/main/News%20%26%20Research%20Summary%20Agent.png)

## Local Setup & Testing

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Fill in `GEMINI_API_KEY` and `TELEGRAM_BOT_TOKEN` in `.env`, then run the test suite and local server:

```bash
pytest -v
uvicorn app.main:app --reload --port 8000
```

## Bot Commands
* `/start` — Display usage instructions and supported input formats.
* `/status` — Show the currently cached document available for follow-up questions.
