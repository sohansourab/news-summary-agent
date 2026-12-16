from unittest.mock import AsyncMock, MagicMock
from fastapi.testclient import TestClient
from app.core.config import get_settings
from app.main import app


def test_health_endpoint():
    with TestClient(app) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}


def test_webhook_rejects_invalid_secret():
    with TestClient(app) as client:
        resp = client.post(
            "/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong_secret"},
            json={"update_id": 1},
        )
        assert resp.status_code == 403


def test_webhook_accepts_valid_secret():
    settings = get_settings()
    with TestClient(app) as client:
        mock_ptb = MagicMock()
        mock_ptb.process_update = AsyncMock()
        client.app.state.ptb_app = mock_ptb

        resp = client.post(
            "/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": settings.WEBHOOK_SECRET},
            json={"update_id": 1},
        )
        assert resp.status_code == 200
        mock_ptb.process_update.assert_awaited_once()
