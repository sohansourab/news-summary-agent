import logging
from fastapi import APIRouter, Header, HTTPException, Request, Response
from telegram import Update
from app.core.config import get_settings

logger = logging.getLogger("news_summary_agent.webhook")
router = APIRouter()


@router.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> Response:
    settings = get_settings()
    if x_telegram_bot_api_secret_token != settings.WEBHOOK_SECRET:
        logger.warning("Rejected webhook request with invalid secret token")
        raise HTTPException(status_code=403, detail="Invalid webhook secret")

    ptb_app = request.app.state.ptb_app
    payload = await request.json()
    update = Update.de_json(payload, ptb_app.bot)
    await ptb_app.process_update(update)
    return Response(status_code=200)
