import os
import secrets
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

ENV_PREFIX = "TICKETFLOW_"
DEFAULT_FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    secret_key: SecretStr = Field(default_factory=lambda: SecretStr(secrets.token_urlsafe(48)))
    seed_password: SecretStr | None = None
    fixtures_dir: Path = DEFAULT_FIXTURES_DIR

    access_token_ttl_minutes: int = Field(default=60, ge=1, le=1440)
    recovery_code_ttl_minutes: int = Field(default=15, ge=1, le=60)
    recovery_code_max_attempts: int = Field(default=5, ge=1, le=10)
    password_min_length: int = Field(default=12, ge=8, le=64)

    rate_limit_window_minutes: int = Field(default=15, ge=1)
    login_max_attempts: int = Field(default=5, ge=1)
    login_max_attempts_per_email: int = Field(default=20, ge=1)
    login_max_attempts_per_ip: int = Field(default=50, ge=1)
    recovery_max_requests: int = Field(default=3, ge=1)
    recovery_max_requests_per_ip: int = Field(default=20, ge=1)
    registration_max_per_ip: int = Field(default=10, ge=1)

    public_base_url: str = Field(default="https://localhost:8000", pattern=r"^https?://[^\s?#]+$")
    invitation_ttl_hours: int = Field(default=72, ge=1, le=168)
    invitations_max_per_user: int = Field(default=30, ge=1)

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    export_max_rows: int = Field(default=2000, ge=1, le=20_000)
    export_max_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)

    @field_validator("secret_key")
    @classmethod
    def _secret_key_is_long_enough(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("TICKETFLOW_SECRET_KEY must have at least 32 characters")
        return value

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        source = os.environ if environ is None else environ
        values = {
            name: source[ENV_PREFIX + name.upper()]
            for name in cls.model_fields
            if source.get(ENV_PREFIX + name.upper())
        }
        return cls.model_validate(values)
