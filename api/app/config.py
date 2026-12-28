"""Read MCDP_* environment variables into settings; no hardcoded secrets."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_DB_PATH = "data/mcdp.duckdb"
AGENT_MODEL_PREFIXES = ("openai", "anthropic", "google", "google-gla", "deepseek")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def _env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, str(default)))


def _validate_agent_model(value: str) -> str:
    """Accept only ``provider:model`` strings for the four supported providers."""
    text = value.strip()
    if not text:
        return ""
    provider, separator, model_name = text.partition(":")
    if (
        not separator
        or provider not in AGENT_MODEL_PREFIXES
        or not model_name
        or any(char.isspace() for char in text)
    ):
        raise ValueError(
            "MCDP_AGENT_MODEL must be provider:model using openai, anthropic, "
            "google, google-gla, or deepseek"
        )
    return text


@dataclass(frozen=True)
class Settings:
    """Environment-driven settings. Secret fields are hidden from repr/logs."""

    public_port: int = field(default_factory=lambda: _env_int("MCDP_PUBLIC_PORT", 18080))
    db_path: Path = field(default_factory=lambda: Path(_env("MCDP_DB_PATH", DEFAULT_DB_PATH)))
    hmac_key: str = field(default_factory=lambda: _env("MCDP_HMAC_KEY"), repr=False)
    min_group_size: int = field(default_factory=lambda: _env_int("MCDP_MIN_GROUP_SIZE", 10))
    rate_limit_per_minute: int = field(
        default_factory=lambda: _env_int("MCDP_RATE_LIMIT_PER_MINUTE", 60)
    )
    agent_model: str = field(default_factory=lambda: _env("MCDP_AGENT_MODEL"))
    agent_rate_limit_per_minute: int = field(
        default_factory=lambda: _env_int("MCDP_AGENT_RATE_LIMIT_PER_MINUTE", 10)
    )
    wrenai_url: str = field(default_factory=lambda: _env("MCDP_WRENAI_URL").strip())
    wrenai_project_id: int = field(
        default_factory=lambda: int(_env("MCDP_WRENAI_PROJECT_ID").strip() or "0")
    )
    wrenai_api_key: str = field(
        default_factory=lambda: _env("MCDP_WRENAI_API_KEY"), repr=False
    )

    def __post_init__(self) -> None:
        if not 1 <= self.public_port <= 65535:
            raise ValueError("MCDP_PUBLIC_PORT must be between 1 and 65535")
        if self.min_group_size < 1:
            raise ValueError("MCDP_MIN_GROUP_SIZE must be at least 1")
        if self.rate_limit_per_minute < 1:
            raise ValueError("MCDP_RATE_LIMIT_PER_MINUTE must be at least 1")
        if self.agent_rate_limit_per_minute < 1:
            raise ValueError("MCDP_AGENT_RATE_LIMIT_PER_MINUTE must be at least 1")
        if not str(self.db_path).strip():
            raise ValueError("MCDP_DB_PATH must not be empty")
        if self.wrenai_url:
            if not self.wrenai_url.startswith(("http://", "https://")):
                raise ValueError("MCDP_WRENAI_URL must be an http(s) URL")
            if self.wrenai_project_id < 1:
                raise ValueError("MCDP_WRENAI_PROJECT_ID must be a positive integer")
        object.__setattr__(self, "agent_model", _validate_agent_model(self.agent_model))

    @classmethod
    def from_env(cls) -> "Settings":
        return cls()

    def __repr__(self) -> str:
        key = "[REDACTED]" if self.hmac_key else ""
        return (
            f"Settings(public_port={self.public_port!r}, db_path={self.db_path!r}, "
            f"hmac_key={key!r}, min_group_size={self.min_group_size!r}, "
            f"rate_limit_per_minute={self.rate_limit_per_minute!r}, "
            f"agent_model={self.agent_model!r}, "
            f"agent_rate_limit_per_minute={self.agent_rate_limit_per_minute!r}, "
            f"wrenai_url={self.wrenai_url!r}, "
            f"wrenai_project_id={self.wrenai_project_id!r}, "
            f"wrenai_api_key={('[REDACTED]' if self.wrenai_api_key else '')!r})"
        )
