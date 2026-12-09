import math
import threading
from collections.abc import Sequence
from datetime import datetime, timedelta

from app.clock import Clock

Key = tuple[str, ...]
_PRUNE_EVERY = 500


class RateLimiter:
    """Thread-safe sliding window counter held in process memory."""

    def __init__(self, clock: Clock, window: timedelta) -> None:
        self._clock = clock
        self._window = window
        self._hits: dict[Key, list[datetime]] = {}
        self._lock = threading.Lock()
        self._calls = 0

    def acquire(self, rules: Sequence[tuple[Key, int]]) -> int | None:
        """Counts one attempt under every key.

        Returns None when allowed. When any key is exhausted nothing is counted and
        the seconds to wait are returned. Check and count happen atomically, so
        parallel requests cannot exceed a limit.
        """
        with self._lock:
            now = self._clock()
            self._calls += 1
            if self._calls % _PRUNE_EVERY == 0:
                for key in list(self._hits):
                    self._live_hits(key, now)

            waits = []
            for key, limit in rules:
                hits = self._live_hits(key, now)
                if len(hits) >= limit:
                    waits.append((hits[-limit] + self._window - now).total_seconds())
            if waits:
                return max(1, math.ceil(max(waits)))

            for key, _ in rules:
                self._hits.setdefault(key, []).append(now)
            return None

    def release(self, key: Key) -> None:
        """Gives back the latest attempt, for requests that turned out legitimate."""
        with self._lock:
            hits = self._hits.get(key)
            if hits:
                hits.pop()

    def reset_prefix(self, prefix: Key) -> None:
        with self._lock:
            for key in [key for key in self._hits if key[: len(prefix)] == prefix]:
                del self._hits[key]

    def _live_hits(self, key: Key, now: datetime) -> list[datetime]:
        hits = [hit for hit in self._hits.get(key, []) if hit + self._window > now]
        if hits:
            self._hits[key] = hits
        else:
            self._hits.pop(key, None)
        return hits
