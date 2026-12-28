"""Settings read MCDP_* env names, validate bounds, and hide secrets."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings

ENV_NAMES = (
    "MCDP_PUBLIC_PORT",
    "MCDP_DB_PATH",
    "MCDP_HMAC_KEY",
    "MCDP_MIN_GROUP_SIZE",
    "MCDP_RATE_LIMIT_PER_MINUTE",
    "MCDP_AGENT_MODEL",
    "MCDP_AGENT_RATE_LIMIT_PER_MINUTE",
    "MCDP_WRENAI_URL",
    "MCDP_WRENAI_PROJECT_ID",
    "MCDP_WRENAI_API_KEY",
)


def test_reads_exact_env_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCDP_PUBLIC_PORT", "19000")
    monkeypatch.setenv("MCDP_DB_PATH", "/tmp/custom-clinical.duckdb")
    monkeypatch.setenv("MCDP_HMAC_KEY", "test-only-key")
    monkeypatch.setenv("MCDP_MIN_GROUP_SIZE", "12")
    monkeypatch.setenv("MCDP_RATE_LIMIT_PER_MINUTE", "7")
    monkeypatch.setenv("MCDP_AGENT_MODEL", "anthropic:claude-sonnet-4-5")
    monkeypatch.setenv("MCDP_AGENT_RATE_LIMIT_PER_MINUTE", "4")

    settings = Settings.from_env()

    assert settings.public_port == 19000
    assert settings.db_path == Path("/tmp/custom-clinical.duckdb")
    assert settings.hmac_key == "test-only-key"
    assert settings.min_group_size == 12
    assert settings.rate_limit_per_minute == 7
    assert settings.agent_model == "anthropic:claude-sonnet-4-5"
    assert settings.agent_rate_limit_per_minute == 4
    assert not hasattr(settings, "db_dsn")
    assert not hasattr(settings, "db_host")


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)

    settings = Settings.from_env()

    assert settings.public_port == 18080
    assert settings.db_path == Path("data/mcdp.duckdb")
    assert settings.hmac_key == ""
    assert settings.min_group_size == 10
    assert settings.rate_limit_per_minute == 60
    assert settings.agent_model == ""
    assert settings.agent_rate_limit_per_minute == 10
    assert settings.wrenai_url == ""
    assert settings.wrenai_project_id == 0
    assert settings.wrenai_api_key == ""


def test_secrets_are_not_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCDP_HMAC_KEY", "super-secret-key")

    settings = Settings.from_env()
    text = repr(settings)

    assert "super-secret-key" not in text
    assert "hmac_key" in text


@pytest.mark.parametrize(
    "kwargs",
    [
        {"public_port": 0},
        {"public_port": 65536},
        {"min_group_size": 0},
        {"rate_limit_per_minute": 0},
        {"db_path": Path("   ")},
        {"agent_rate_limit_per_minute": 0},
        {"agent_model": "bogus:model"},
        {"agent_model": "openai"},
        {"agent_model": "openai:"},
        {"agent_model": ":model"},
        {"agent_model": "openai:bad model"},
    ],
)
def test_invalid_settings_rejected(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        Settings(**kwargs)


def test_wrenai_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCDP_WRENAI_URL", "https://wren.example/api/v1/generate_sql")
    monkeypatch.setenv("MCDP_WRENAI_PROJECT_ID", "42")
    monkeypatch.setenv("MCDP_WRENAI_API_KEY", "wren-super-secret")

    settings = Settings.from_env()
    text = repr(settings)

    assert settings.wrenai_url == "https://wren.example/api/v1/generate_sql"
    assert settings.wrenai_project_id == 42
    assert settings.wrenai_api_key == "wren-super-secret"
    assert "wren-super-secret" not in text
    assert "wrenai_api_key='[REDACTED]'" in text


@pytest.mark.parametrize(
    "kwargs",
    [
        {"wrenai_url": "ftp://wren.example", "wrenai_project_id": 1},
        {"wrenai_url": "https://wren.example", "wrenai_project_id": 0},
    ],
)
def test_invalid_wrenai_settings_rejected(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        Settings(**kwargs)


@pytest.mark.parametrize(
    "model",
    [
        "openai:gpt-4.1-mini",
        "anthropic:claude-sonnet-4-5",
        "google:gemini-2.5-flash",
        "google-gla:gemini-2.5-flash",
        "deepseek:deepseek-chat",
    ],
)
def test_supported_agent_model_strings(model: str) -> None:
    assert Settings(agent_model=model).agent_model == model
