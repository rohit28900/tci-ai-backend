from typing import Literal

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    model_config = SettingsConfigDict(hide_input_in_errors=True, env_ignore_empty=True)

    app_env: Literal["development", "test", "production"] = "production"
    db_auto_create_tables: bool = False
    database_url: SecretStr
    database_connect_timeout_seconds: int = Field(default=3, ge=2, le=30)
    database_statement_timeout_ms: int = Field(default=3000, ge=500, le=30000)
    database_pool_size: int = Field(default=5, ge=1, le=50)
    object_store_endpoint: str | None = None
    object_store_download_endpoint: AnyHttpUrl | None = None
    object_store_access_key: str | None = None
    object_store_secret_key: SecretStr | None = None
    object_store_bucket: str = "tci-documents"
    embedding_base_url: AnyHttpUrl | None = None
    embedding_model: str | None = None
    embedding_dimensions: int | None = Field(default=None, ge=1, le=8192)
    embedding_api_key: SecretStr | None = None
    chat_base_url: AnyHttpUrl | None = None
    chat_model: str | None = None
    chat_api_key: SecretStr | None = None
    chat_context_window: int = Field(default=8192, ge=1024)
    chat_max_output_tokens: int = Field(default=700, ge=64, le=4096)
    chat_use_vllm_tokenizer: bool = False
    clamav_host: str | None = None
    clamav_port: int = Field(default=3310, ge=1, le=65535)
    upload_scan_required: bool = False
    metrics_enabled: bool = False
    worker_metrics_port: int | None = Field(default=None, ge=1, le=65535)
    langfuse_base_url: AnyHttpUrl | None = None
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        try:
            url = make_url(value.get_secret_value())
        except (ArgumentError, ValueError):
            raise ValueError("DATABASE_URL must be a PostgreSQL psycopg URL") from None
        if url.drivername != "postgresql+psycopg" or not url.database:
            raise ValueError("DATABASE_URL must use postgresql+psycopg and specify a database")
        return value

    @model_validator(mode="after")
    def restrict_table_creation(self) -> "Settings":
        if self.db_auto_create_tables and self.app_env != "development":
            raise ValueError("DB_AUTO_CREATE_TABLES is available only in development")
        storage_fields = (self.object_store_endpoint, self.object_store_access_key, self.object_store_secret_key)
        if (any(storage_fields) or self.object_store_download_endpoint) and not all(storage_fields):
            raise ValueError("Object storage requires an endpoint and both credentials")
        embedding_fields = (self.embedding_base_url, self.embedding_model, self.embedding_dimensions)
        if any(embedding_fields) and not all(embedding_fields):
            raise ValueError("Embedding indexing requires a base URL, model, dimensions")
        if (self.chat_base_url or self.chat_model or self.chat_api_key) and not (self.chat_base_url and self.chat_model):
            raise ValueError("Answer generation requires a chat base URL and model")
        if self.chat_max_output_tokens + 256 >= self.chat_context_window:
            raise ValueError("Chat context window must leave room for the prompt")
        if self.chat_use_vllm_tokenizer and (
            not self.chat_base_url or not (self.chat_base_url.path or "").rstrip("/").endswith("/v1")
        ):
            raise ValueError("The vLLM tokenizer requires a chat base URL ending in /v1")
        return self
