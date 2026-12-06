from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or .env file."""

    rate_parser_secret_key: str = "dev-secret-key"
    environment: str = "development"
    port: int = 8000
    ocr_engine: str = "auto"  # auto | rapidocr | paddleocr
    http_timeout_seconds: float = 30.0
    webhook_max_retries: int = 3
    low_confidence_threshold: float = 0.70
    neighbor_outlier_threshold: float = 2.0

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
