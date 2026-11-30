"""Validated process-local settings; no import-time environment access."""

from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    """Construct once at an application's entry point and inject explicitly."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    database_url: str = "postgresql+psycopg://deribit:deribit@localhost:5432/deribit"
    broker_url: str = "redis://127.0.0.1:6379/0"
    deribit_base_url: str = "https://www.deribit.com/api/v2/"
    http_timeout_seconds: float = Field(default=10.0, gt=0, le=30)
    http_trust_env: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    celery_schedule_file: str = "celerybeat-schedule"

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        url = make_url(value)
        if url.drivername != "postgresql+psycopg" or not url.database:
            raise ValueError("DATABASE_URL must use postgresql+psycopg and specify a database")
        return value

    @field_validator("broker_url")
    @classmethod
    def validate_broker_url(cls, value: str) -> str:
        url = urlparse(value)
        if url.scheme not in {"redis", "rediss"} or not url.hostname:
            raise ValueError("BROKER_URL must be a Redis URL")
        return value

    @field_validator("deribit_base_url")
    @classmethod
    def validate_deribit_base_url(cls, value: str) -> str:
        url = urlparse(value)
        if url.scheme not in {"http", "https"} or not url.hostname:
            raise ValueError("DERIBIT_BASE_URL must be an HTTP(S) URL")
        if url.query or url.fragment or url.username or url.password:
            raise ValueError("DERIBIT_BASE_URL cannot contain credentials, query, or fragment")
        return value.rstrip("/") + "/"
