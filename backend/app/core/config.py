"""Application configuration using Pydantic V2 settings."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings with environment variable support."""

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=False)

    # Database
    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/pas"
    )
    database_pool_size: int = Field(default=10)
    database_max_overflow: int = Field(default=20)

    # Redis
    redis_url: str = Field(default="redis://localhost:6379/0")

    # OpenAI
    openai_api_key: str = Field(default="")
    embedding_model: str = Field(default="text-embedding-3-small")
    embedding_dimension: int = Field(default=1536)
    llm_model: str = Field(default="gpt-5-mini")

    # Storage
    upload_dir: str = Field(default="/app/uploads")

    # CORS
    cors_origins: list[str] = Field(
        default=[
            "http://localhost:3000",
            "http://frontend:3000",
            "http://localhost:8000",
        ]
    )

    # Application
    app_name: str = Field(default="Profile Analysis System")
    app_version: str = Field(default="0.0.1")
    debug: bool = Field(default=False)

    # Celery
    celery_broker_url: str | None = Field(default=None)
    celery_result_backend: str | None = Field(default=None)

    def __init__(self, **kwargs):
        """Initialize settings and set Celery URLs from Redis URL."""
        super().__init__(**kwargs)
        # Auto-configure Celery URLs from Redis URL if not explicitly set
        if not self.celery_broker_url:
            self.celery_broker_url = self.redis_url
        if not self.celery_result_backend:
            self.celery_result_backend = self.redis_url


# Global settings instance
settings = Settings()
