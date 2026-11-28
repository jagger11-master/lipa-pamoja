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
    APP_BASE_URL: str = os.getenv("APP_BASE_URL", "https://lipapamoja.co.tz")
    DEBUG: bool = os.getenv("DEBUG", "false").lower() == "true"

    # Which mobile-money provider to use: "tembo" or "snippe"
    PAYMENT_PROVIDER: str = (os.getenv("PAYMENT_PROVIDER") or "tembo").lower()

    # Snippe — https://docs.snippe.sh/docs/2026-01-25
    SNIPPE_BASE_URL: str = os.getenv("SNIPPE_BASE_URL", "https://api.snippe.sh")
    SNIPPE_API_KEY: str = os.getenv("SNIPPE_API_KEY", "")
    # Signing key from Snippe Dashboard -> Settings -> Webhook Secret
    SNIPPE_WEBHOOK_SECRET: str = os.getenv("SNIPPE_WEBHOOK_SECRET", "")
    # Snippe requires a customer email on every payment; customers here have none, so the
    # business's own email is used.
    SNIPPE_CUSTOMER_EMAIL: str = os.getenv("SNIPPE_CUSTOMER_EMAIL", "")
    # Public HTTPS URL Snippe posts results to. Defaults to APP_BASE_URL/webhooks/snippe.
    SNIPPE_WEBHOOK_URL: str = os.getenv("SNIPPE_WEBHOOK_URL", "")

    # Tembo MoMo Collection v2 — https://tembo.gitbook.io/tembo
    TEMBO_BASE_URL: str = os.getenv("TEMBO_BASE_URL", "https://sandbox.temboplus.com/tembo")
    TEMBO_ACCOUNT_ID: str = os.getenv("TEMBO_ACCOUNT_ID", "")
    TEMBO_SECRET_KEY: str = os.getenv("TEMBO_SECRET_KEY", "")
    # Public HTTPS URL Tembo posts payment results to. Defaults to APP_BASE_URL/webhooks/payment.
    TEMBO_CALLBACK_URL: str = os.getenv("TEMBO_CALLBACK_URL", "")

    # Briq (Karibu) SMS — https://docs.briq.tz
    BRIQ_BASE_URL: str = os.getenv("BRIQ_BASE_URL", "https://karibu.briq.tz")
    BRIQ_API_KEY: str = os.getenv("BRIQ_API_KEY", "")
    BRIQ_SENDER_ID: str = os.getenv("BRIQ_SENDER_ID", "")

    # Nebius Token Factory (OpenAI-compatible) — used only to explain model results
    NEBIUS_API_KEY: str = os.getenv("NEBIUS_API_KEY", "")
    NEBIUS_BASE_URL: str = os.getenv("NEBIUS_BASE_URL", "https://api.tokenfactory.nebius.com/v1/")
    NEBIUS_MODEL: str = os.getenv("NEBIUS_MODEL", "deepseek-ai/DeepSeek-V4.1-Flash-1017")

    @property
    def snippe_webhook_url(self) -> str:
        return self.SNIPPE_WEBHOOK_URL or f"{self.APP_BASE_URL.rstrip('/')}/webhooks/snippe"

    @property
    def tembo_callback_url(self) -> str:
        return self.TEMBO_CALLBACK_URL or f"{self.APP_BASE_URL.rstrip('/')}/webhooks/payment"


settings = Settings()
