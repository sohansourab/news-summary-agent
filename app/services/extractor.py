import asyncio
import logging
import pymupdf
import trafilatura

logger = logging.getLogger("news_summary_agent.extractor")


def _extract_pdf_sync(file_path: str) -> str:
    pages: list[str] = []
    with pymupdf.open(file_path) as doc:
        for page in doc:
            text = page.get_text("text", sort=True).strip()
            if text:
                pages.append(text)
    return "\n\n".join(pages).strip()


def _extract_url_sync(url: str) -> str:
    downloaded = trafilatura.fetch_url(url)
    if not downloaded:
        raise ValueError(f"Could not download content from URL: {url}")
    text = trafilatura.extract(
        downloaded,
        include_comments=False,
        include_tables=True,
        favor_recall=True,
    )
    if not text or len(text.strip()) < 100:
        raise ValueError("No readable article body found at that URL.")
    return text.strip()


async def extract_pdf(file_path: str) -> str:
    logger.info(f"Extracting text from PDF: {file_path}")
    return await asyncio.to_thread(_extract_pdf_sync, file_path)


async def extract_url(url: str) -> str:
    logger.info(f"Fetching and parsing URL: {url}")
    return await asyncio.to_thread(_extract_url_sync, url)
