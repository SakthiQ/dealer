"""Run settings, read from the environment or .env (see .env.example)."""

from __future__ import annotations

from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PACKAGE_DIR.parent
PROMPTS_DIR = PACKAGE_DIR / "prompts"
DEFAULT_POLICY = PROJECT_DIR / "policies" / "credit_policy_v1.yaml"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    anthropic_api_key: SecretStr | None = Field(default=None, alias="ANTHROPIC_API_KEY")
    provider: str = Field(default="gemini", alias="DEAL_PROVIDER")  # "anthropic" or "gemini"
    google_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("GEMINI_API_KEY", "GOOGLE_API_KEY")
    )
    gemini_model: str = Field(
        default="gemini-3.5-flash-lite", validation_alias=AliasChoices("GEMINI_MODEL", "DEAL_GEMINI_MODEL")
    )
    main_model: str = Field(default="claude-sonnet-5-5", alias="DEAL_MAIN_MODEL")
    repair_model: str = Field(default="claude-haiku-5-5", alias="DEAL_REPAIR_MODEL")
    temperature: float | None = None  # the current models reject non-default values, so it is not sent
    max_llm_retries: int = 3  # inside the gateway (tenacity), never in the graph
    ollama_base_url: str = Field("http://127.0.0.1:11435", alias="OLLAMA_BASE_URL")
    ollama_model: str = Field("gemma4:e4b", alias="OLLAMA_MODEL")
    ollama_timeout_s: float = Field(600, ge=1, alias="OLLAMA_TIMEOUT_S")
    ollama_disable_thinking: bool = Field(False, alias="OLLAMA_DISABLE_THINKING")
    ollama_num_ctx: int = Field(24576, ge=2048, alias="OLLAMA_NUM_CTX")
    request_timeout_s: float = 120.0

    # Optional: USD per million tokens, to price runs. Left at 0, cost is reported as not configured.
    price_in_per_mtok: float = Field(default=0.0, alias="DEAL_PRICE_IN_PER_MTOK")
    price_out_per_mtok: float = Field(default=0.0, alias="DEAL_PRICE_OUT_PER_MTOK")

    langsmith_enabled: bool = Field(default=False, alias="DEAL_LANGSMITH_ENABLED")
    cache_enabled: bool = Field(default=False, alias="DEAL_CACHE_ENABLED")
    human_review_pause: bool = False  # interrupt() before assembly; off by default
    second_read: bool = True  # second read of model-judged rules with evidence reversed

    runs_dir: Path = PROJECT_DIR / "runs"
    checkpoint_db: Path = PROJECT_DIR / "runs" / "checkpoints.sqlite"


def get_settings() -> Settings:
    return Settings()
