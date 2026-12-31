from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized, type-validated application settings loaded from environment."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
     
    )

    # App
    app_env: Literal["development", "staging", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    
    #External RAG Service (Project #1)
    rag_base_url: str = "http://localhost:8001"
    rag_timeout_s: float = 90.0

    # Groq (primary cloud provider)
    groq_api_key: SecretStr | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_text_model: str = "openai/gpt-oss-120b"
    groq_vision_model: str = "qwen/qwen3.8-27b"

    # Ollama (local fallback provider)
    ollama_base_url: str = "http://localhost:11434"
    ollama_text_model: str = "qwen2.5:7b"
    ollama_vision_model: str = "llava:7b"

    # Resilience & concurrency controls
    llm_timeout_seconds: float = Field(default=30.0, gt=0.0, le=300.0)
    ollama_timeout_seconds: float = Field(default=90.0, gt=0.0, le=600.0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    llm_retry_base_delay_seconds: float = Field(default=0.5, gt=0.0, le=10.0)
    llm_max_concurrency: int = Field(default=4, ge=1, le=64)
    enable_ollama_fallback: bool = True

    @property
    def has_groq_key(self) -> bool:
        return bool(self.groq_api_key and self.groq_api_key.get_secret_value().strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
