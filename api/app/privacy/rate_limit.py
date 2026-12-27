"""In-memory per-client sliding-window rate limiter for query endpoints."""

from __future__ import annotations

import hashlib
import threading
import time
from collections import deque
from collections.abc import Callable

DEFAULT_WINDOW_SECONDS = 60.0
MAX_TRACKED_CLIENTS = 4096


def client_key(host: str | None) -> str:
    """Hash a client host into a short ephemeral key; raw addresses are not retained."""
    text = (host or "unknown").strip() or "unknown"
    return hashlib.sha256(f"client:{text}".encode("utf-8")).hexdigest()[:16]


def _require_limit(limit: int) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be a positive integer")
    return limit


def _require_window(window_seconds: float) -> float:
    if (
        isinstance(window_seconds, bool)
        or not isinstance(window_seconds, (int, float))
        or window_seconds <= 0
    ):
        raise ValueError("window_seconds must be positive")
    return float(window_seconds)


class ClientRateLimiter:
    """Sliding-window budget keyed by a hashed client key.

    State is process-local memory only (single API worker); no client address is
    written to logs, audit details, or the database.
    """

    def __init__(
        self,
        limit: int,
        *,
        window_seconds: float = DEFAULT_WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = _require_limit(limit)
        self._window = _require_window(window_seconds)
        self._clock = clock
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        """Record a request for ``key``; False when its window budget is exhausted."""
        now = self._clock()
        cutoff = now - self._window
        with self._lock:
            events = self._events.setdefault(key, deque())
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= self._limit:
                return False
            events.append(now)
            if len(self._events) > MAX_TRACKED_CLIENTS:
                self._prune(cutoff)
            return True

    def _prune(self, cutoff: float) -> None:
        stale = [
            key
            for key, events in self._events.items()
            if not events or events[-1] <= cutoff
        ]
        for key in stale:
            del self._events[key]
