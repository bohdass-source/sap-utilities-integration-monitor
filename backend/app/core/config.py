from functools import lru_cache
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[3]
INSECURE_VALUES = {"", "changeme", "change-me", "secret", "password", "demo", "admin", "postgres"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    environment: Literal["local", "test", "production"] = "local"
    demo_mode: bool = True
    log_level: str = "INFO"
    metrics_port: int = 9100
    database_url: str = "postgresql+asyncpg://suim:suim@127.0.0.1:55433/suim"
    db_pool_size: int = 10

    session_ttl_minutes: int = 480
    cookie_secure: bool = False
    cookie_name: str = "suim_session"
    demo_user_password: SecretStr = SecretStr("")
    source_token_pepper: SecretStr = SecretStr("")
    login_rate_per_minute: int = 10
    explain_rate_per_minute: int = 20

    simulator_url: str = "http://127.0.0.1:8090"
    simulator_token: SecretStr = SecretStr("")
    fixtures_dir: Path = ROOT / "fixtures"
    runbooks_dir: Path = ROOT / "runbooks" / "de"
    import_dir: Path = ROOT / "imports"
    import_max_bytes: int = 20_000_000
    import_max_line_bytes: int = 32_000

    worker_batch_size: int = 200
    job_lease_seconds: int = 60
    job_max_attempts: int = 5
    worker_poll_seconds: float = 0.5
    scheduler_interval_seconds: float = 5.0
    live_poll_seconds: float = 30.0

    collect_page_size: int = 500
    collect_max_pages: int = 200
    collect_overlap: int = 25
    collect_max_retries: int = Field(default=3, ge=0, le=3)
    collect_backoff_base: float = 0.2
    collect_time_budget_seconds: float = 60.0
    collect_timeout_seconds: float = 10.0
    collect_max_response_bytes: int = 5_000_000

    # P1. Everything below stays off unless an administrator configures it.
    ai_provider: Literal["rules", "ollama", "openai"] = "rules"
    ai_external_enabled: bool = False
    ai_timeout_seconds: float = 60.0
    ollama_url: str = ""
    ollama_model: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_api_key: SecretStr = SecretStr("")
    openai_model: str = ""
    semantic_search_enabled: bool = False
    embedding_model: str = "bge-m3"

    cpi_live_enabled: bool = False
    cpi_base_url: str = ""
    cpi_bearer_token: SecretStr = SecretStr("")

    @model_validator(mode="after")
    def _guard_live_source(self) -> Self:
        if self.cpi_live_enabled:
            url = urlsplit(self.cpi_base_url)
            if url.scheme != "https" or not url.hostname or url.username or url.query:
                raise ValueError("CPI_BASE_URL must be an https address without credentials or query")
            if not self.cpi_bearer_token.get_secret_value():
                raise ValueError("CPI_LIVE_ENABLED needs CPI_BEARER_TOKEN")
        return self

    @model_validator(mode="after")
    def _guard_production(self) -> Self:
        if self.environment != "production":
            return self
        problems: list[str] = []
        if self.demo_mode:
            problems.append("DEMO_MODE must be false")
        if self.demo_user_password.get_secret_value():
            problems.append("DEMO_USER_PASSWORD must not be set")
        if not self.cookie_secure:
            problems.append("COOKIE_SECURE must be true")
        if len(self.source_token_pepper.get_secret_value()) < 32:
            problems.append("SOURCE_TOKEN_PEPPER needs at least 32 random characters")
        if (make_url(self.database_url).password or "").lower() in {*INSECURE_VALUES, "suim"}:
            problems.append("DATABASE_URL uses a default or empty password")
        if problems:
            raise ValueError("unsafe production configuration: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
