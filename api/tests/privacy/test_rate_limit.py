"""Per-client sliding-window rate limiter and ephemeral client keys."""

from __future__ import annotations

import re

import pytest

from app.privacy import rate_limit


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_client_key_is_hashed_and_stable() -> None:
    first = rate_limit.client_key("203.0.113.7")
    second = rate_limit.client_key(" 203.0.113.7 ")
    other = rate_limit.client_key("203.0.113.8")

    assert first == second
    assert first != other
    assert re.fullmatch(r"[0-9a-f]{16}", first)
    assert "203.0.113.7" not in first
    assert rate_limit.client_key(None) == rate_limit.client_key("")
    assert "unknown" not in rate_limit.client_key(None)


def test_limiter_allows_limit_then_refuses_and_recovers_after_window() -> None:
    clock = _FakeClock()
    limiter = rate_limit.ClientRateLimiter(2, window_seconds=60, clock=clock)
    key = rate_limit.client_key("client-a")

    assert limiter.allow(key) is True
    assert limiter.allow(key) is True
    assert limiter.allow(key) is False
    assert limiter.allow(rate_limit.client_key("client-b")) is True

    clock.now = 61.0
    assert limiter.allow(key) is True
    assert limiter.allow(key) is True
    assert limiter.allow(key) is False


def test_limiter_prunes_stale_clients_when_tracking_cap_exceeded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rate_limit, "MAX_TRACKED_CLIENTS", 2)
    clock = _FakeClock()
    limiter = rate_limit.ClientRateLimiter(1, window_seconds=10, clock=clock)
    assert limiter.allow("a") is True
    assert limiter.allow("b") is True
    clock.now = 11.0
    assert limiter.allow("c") is True
    assert limiter.allow("a") is True


@pytest.mark.parametrize("bad_limit", [0, -1, True, False, "2", 1.5])
def test_invalid_limit_refused(bad_limit: object) -> None:
    with pytest.raises(ValueError):
        rate_limit.ClientRateLimiter(bad_limit)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_window", [0, -1, True, "60", None])
def test_invalid_window_refused(bad_window: object) -> None:
    with pytest.raises(ValueError):
        rate_limit.ClientRateLimiter(2, window_seconds=bad_window)  # type: ignore[arg-type]
