"""Kufizimi i kërkesave sipas një çelësi (p.sh. IP-ja): të shumtën `limit` brenda `window`.

Në memorie, për çdo proces: mjafton për një server të vetëm (si instalimi te çdo klient).
"""

import time
from collections import deque

# Çdo kaq regjistrime pastrohen çelësat pa aktivitet, që memoria të mos rritet pa kufi.
_PRUNE_EVERY = 1000


class RateLimiter:
    def __init__(self, limit: int, window: float) -> None:
        self.limit = limit
        self.window = window
        self._hits: dict[str, deque[float]] = {}
        self._since_prune = 0

    def _recent(self, key: str, now: float) -> deque[float] | None:
        hits = self._hits.get(key)
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        return hits

    def allowed(self, key: str, now: float | None = None) -> bool:
        """A ka vend për një tjetër? Nuk regjistron asgjë (shih `record`)."""
        now = time.monotonic() if now is None else now
        hits = self._recent(key, now)
        return hits is None or len(hits) < self.limit

    def reset(self, key: str) -> None:
        self._hits.pop(key, None)

    def record(self, key: str, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        self._hits.setdefault(key, deque()).append(now)
        self._since_prune += 1
        if self._since_prune >= _PRUNE_EVERY:
            self._since_prune = 0
            for stale in [k for k in self._hits if not self._recent(k, now)]:
                del self._hits[stale]
