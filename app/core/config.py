from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    GEMINI_API_KEY: str
    GROQ_API_KEY: str = ""
    TELEGRAM_BOT_TOKEN: str
    WEBHOOK_URL: str = "http://localhost:8000"
    WEBHOOK_SECRET: str = "dev_secret_token"
    ADMIN_USER_ID: int = 0
    DAILY_LIMIT: int = 5
    DB_PATH: str = "data/bot_state.db"
    GEMINI_MODEL: str = "gemini-2.5-flash"
    GROQ_MODEL: str = "llama-3.3-70b-versatile"
    LOG_LEVEL: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
