from functools import lru_cache
import re
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or .env file."""

    rate_parser_secret_key: str = "dev-secret-key"
    environment: str = "development"
    rate_chart_app_url: str = ""
    port: int = 8000
    ocr_engine: str = "auto"  # auto | rapidocr | paddleocr
    http_timeout_seconds: float = 30.0
    webhook_max_retries: int = 3
    low_confidence_threshold: float = 0.70
    neighbor_outlier_threshold: float = 2.0

    @model_validator(mode="after")
    def check_deployment(self) -> "Settings":
        local = self.environment.lower() in {"development", "test"}
        origin = self.rate_chart_app_url.rstrip("/")
        if not local and (len(self.rate_parser_secret_key.strip()) < 32 or
                          self.rate_parser_secret_key == "change-me-to-match-nextjs-secret"):
            raise ValueError("Configure a private parser key of at least 32 characters")
        if not local or origin:
            if not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?", origin) and not (
                local and re.fullmatch(r"http://(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]+)?", origin)
            ):
                raise ValueError("Set RATE_CHART_APP_URL to the Dairy-Mate HTTPS origin")
        self.rate_chart_app_url = origin
        return self

    model_config = SettingsConfigDict(
        hide_input_in_errors=True,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
