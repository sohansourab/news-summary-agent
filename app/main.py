from contextlib import asynccontextmanager
from fastapi import FastAPI
from telegram import Update

from app.api.webhook import router as webhook_router
from app.bot.handlers import build_telegram_app
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.repositories.storage import StorageRepository
from app.services.summarizer import SummarizerService

logger = setup_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    storage = StorageRepository()
    await storage.init_db()

    summarizer = SummarizerService()
    ptb_app = build_telegram_app(storage=storage, summarizer=summarizer, use_webhook=True)
    app.state.ptb_app = ptb_app

    await ptb_app.initialize()
    if settings.WEBHOOK_URL.startswith("https://"):
        webhook_target = f"{settings.WEBHOOK_URL.rstrip('/')}/webhook"
        await ptb_app.bot.set_webhook(
            url=webhook_target,
            secret_token=settings.WEBHOOK_SECRET,
            allowed_updates=Update.ALL_TYPES,
        )
        logger.info(f"Registered Telegram webhook at {webhook_target}")
    else:
        logger.warning("WEBHOOK_URL is not HTTPS; skipping set_webhook (local dev mode)")

    await ptb_app.start()
    yield
    await ptb_app.stop()
    await ptb_app.shutdown()


app = FastAPI(title="News & Research Summary Agent", lifespan=lifespan)
app.include_router(webhook_router)
