"""Configuration management for LeadFlow AI."""

import os
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE_PATH = PROJECT_ROOT / ".env"
load_dotenv(ENV_FILE_PATH)


class Settings(BaseSettings):
    """Application settings loaded from environment variables without hardcoding secrets."""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE_PATH),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM settings
    gemini_api_key: str | None = Field(default=None, alias="GEMINI_API_KEY")
    google_api_key: str | None = Field(default=None, alias="GOOGLE_API_KEY")
    gemini_model: str = Field(default="gemini-2.5-flash", alias="GEMINI_MODEL")
    gemini_timeout_seconds: float = Field(default=15.0, alias="GEMINI_TIMEOUT_SECONDS")
    prompt_version: Literal["v1", "v2"] = Field(default="v2", alias="PROMPT_VERSION")

    # Database settings
    database_url: str = Field(
        default=f"sqlite:///{(PROJECT_ROOT / 'leadflow.db').as_posix()}",
        alias="DATABASE_URL",
    )

    # API & Dashboard
    api_host: str = Field(default="127.0.0.1", alias="API_HOST")
    api_port: int = Field(default=8000, alias="API_PORT")
    api_base_url: str = Field(default="http://127.0.0.1:8000", alias="API_BASE_URL")

    # Scoring & Routing
    hot_score_threshold: int = Field(default=70, alias="HOT_SCORE_THRESHOLD")
    warm_score_threshold: int = Field(default=40, alias="WARM_SCORE_THRESHOLD")
    low_confidence_threshold: float = Field(default=0.60, alias="LOW_CONFIDENCE_THRESHOLD")

    # Follow-up & Reliability
    max_automated_followups: int = Field(default=2, alias="MAX_AUTOMATED_FOLLOWUPS")
    llm_max_retries: int = Field(default=2, alias="LLM_MAX_RETRIES")
    delivery_max_retries: int = Field(default=3, alias="DELIVERY_MAX_RETRIES")
    delivery_simulation_failure_rate: float = Field(
        default=0.0, alias="DELIVERY_SIMULATION_FAILURE_RATE"
    )

    @property
    def active_api_key(self) -> str | None:
        """Return configured GEMINI_API_KEY or fallback GOOGLE_API_KEY."""
        for candidate in (self.gemini_api_key, self.google_api_key):
            if candidate and candidate.strip():
                return candidate.strip()
        return None

    @property
    def is_llm_configured(self) -> bool:
        """Return True if a non-empty Gemini API key is configured."""
        return bool(self.active_api_key)

    @property
    def llm_status_reason(self) -> str:
        """Explain clearly why Gemini API or deterministic fallback is active."""
        if self.gemini_api_key and self.gemini_api_key.strip():
            return "GEMINI_API_KEY detected; Gemini LLM qualification is active."
        if self.google_api_key and self.google_api_key.strip():
            return "GOOGLE_API_KEY detected; Gemini LLM qualification is active."
        if not ENV_FILE_PATH.exists():
            return "No .env file found and GEMINI_API_KEY is not set in environment variables."
        return ".env file exists, but GEMINI_API_KEY is empty or unset."

    def safe_summary(self) -> dict:
        """Return non-sensitive configuration for diagnostics and settings UI."""
        return {
            "env_file_exists": ENV_FILE_PATH.exists(),
            "llm_configured": self.is_llm_configured,
            "llm_mode": "gemini" if self.is_llm_configured else "deterministic_fallback",
            "llm_status_reason": self.llm_status_reason,
            "gemini_model": self.gemini_model,
            "gemini_timeout_seconds": self.gemini_timeout_seconds,
            "prompt_version": self.prompt_version,
            "hot_score_threshold": self.hot_score_threshold,
            "warm_score_threshold": self.warm_score_threshold,
            "low_confidence_threshold": self.low_confidence_threshold,
            "max_automated_followups": self.max_automated_followups,
            "llm_max_retries": self.llm_max_retries,
            "delivery_max_retries": self.delivery_max_retries,
            "database_backend": "sqlite",
        }


def reload_settings() -> Settings:
    """Reload .env (without overwriting explicit OS environment variables) and return fresh Settings."""
    if ENV_FILE_PATH.exists():
        load_dotenv(ENV_FILE_PATH, override=False)
    # Re-read .env values for keys not explicitly set in OS environment
    if not os.environ.get("GEMINI_API_KEY") and ENV_FILE_PATH.exists():
        load_dotenv(ENV_FILE_PATH, override=True)
    return Settings()


def get_settings() -> Settings:
    """Return current application settings (reflects .env updates without stale cache)."""
    return reload_settings()
