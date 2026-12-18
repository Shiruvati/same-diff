from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BACKEND_DIR / "data" / "samediff.sqlite3"


class Settings(BaseSettings):
    """Server-side configuration. Secret values are never logged or sent to clients."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    samediff_host: str = Field(default="127.0.0.1")
    samediff_port: int = Field(default=8000, ge=1, le=65535)
    samediff_db_path: str = Field(default=str(DEFAULT_DB_PATH))
    samediff_allowed_origins: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000"
    )
    samediff_max_repeats: int = Field(default=20, ge=1, le=50)
    samediff_max_import_bytes: int = Field(default=1_048_576, ge=1024, le=10_485_760)
    samediff_operator_alias: str = Field(default="local-operator")

    # ScaleDown Decisions API (optional)
    scaledown_api_key: SecretStr | None = Field(default=None)
    scaledown_base_url: str = Field(default="https://api.scaledown.ai")
    scaledown_model: str = Field(default="classify-1")
    scaledown_connect_timeout_s: float = Field(default=5.0, ge=0.5, le=30.0)
    scaledown_read_timeout_s: float = Field(default=15.0, ge=1.0, le=60.0)
    scaledown_max_concurrency: int = Field(default=2, ge=1, le=8)
    scaledown_max_calls_per_experiment: int = Field(default=25, ge=1, le=200)

    # Proofline API (optional)
    proofline_token: SecretStr | None = Field(default=None)
    proofline_organization_id: str | None = Field(default=None)
    proofline_base_url: str = Field(default="https://proofline.sh")
    proofline_allowed_repos: str = Field(default="")
    proofline_timeout_s: float = Field(default=15.0, ge=1.0, le=60.0)

    # GitHub REST API (optional, read-only)
    github_token: SecretStr | None = Field(default=None)
    github_api_base_url: str = Field(default="https://api.github.com")
    github_allowed_repos: str = Field(default="")
    github_timeout_s: float = Field(default=15.0, ge=1.0, le=60.0)

    @field_validator("scaledown_base_url")
    @classmethod
    def validate_scaledown_origin(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if cleaned != "https://api.scaledown.ai":
            raise ValueError(
                "SCALEDOWN_BASE_URL must be restricted to the official HTTPS origin https://api.scaledown.ai"
            )
        return cleaned

    @field_validator("proofline_base_url")
    @classmethod
    def validate_proofline_origin(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if cleaned != "https://proofline.sh":
            raise ValueError(
                "PROOFLINE_BASE_URL must be restricted to the official HTTPS origin https://proofline.sh"
            )
        return cleaned

    @field_validator("github_api_base_url")
    @classmethod
    def validate_github_origin(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if cleaned != "https://api.github.com":
            raise ValueError(
                "GITHUB_API_BASE_URL must be restricted to the official HTTPS origin https://api.github.com"
            )
        return cleaned

    @property
    def allowed_origins_list(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.samediff_allowed_origins.split(",")
            if origin.strip()
        ]

    @property
    def proofline_allowed_repo_set(self) -> set[str]:
        return {
            repo.strip().lower()
            for repo in self.proofline_allowed_repos.split(",")
            if repo.strip()
        }

    @property
    def github_allowed_repo_set(self) -> set[str]:
        return {
            repo.strip().lower()
            for repo in self.github_allowed_repos.split(",")
            if repo.strip()
        }

    @property
    def has_scaledown_key(self) -> bool:
        return bool(self.scaledown_api_key and self.scaledown_api_key.get_secret_value().strip())

    @property
    def has_proofline_credentials(self) -> bool:
        return bool(
            self.proofline_token
            and self.proofline_token.get_secret_value().strip()
            and self.proofline_organization_id
            and self.proofline_organization_id.strip()
        )

    @property
    def has_github_token(self) -> bool:
        return bool(self.github_token and self.github_token.get_secret_value().strip())

    def db_path(self) -> Path:
        return Path(self.samediff_db_path).expanduser().resolve()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def clear_settings_cache() -> None:
    get_settings.cache_clear()


IntegrationMode = Literal["configured", "unconfigured"]
