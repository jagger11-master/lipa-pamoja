"""Application configuration loaded from environment variables."""
import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    """Application settings."""

    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        "postgresql://user:pass@localhost:5432/lipapamoja"
    )
    SMS_API_KEY: str = os.getenv("SMS_API_KEY", "")
    TEMBO_API_KEY: str = os.getenv("TEMBO_API_KEY", "")
    APP_BASE_URL: str = os.getenv("APP_BASE_URL", "https://lipapamoja.co.tz")
    DEBUG: bool = os.getenv("DEBUG", "false").lower() == "true"


settings = Settings()
