"""Kufizimi i kërkesave sipas një çelësi (p.sh. IP-ja): të shumtën `limit` brenda `window`.

Në memorie, për çdo proces: mjafton për një server të vetëm me NJË proces uvicorn (si
instalimi te çdo klient, shih Dockerfile). Me disa procese ose replika çdo njëri ka
numëruesin e vet dhe kufiri shumëzohet: atëherë duhet një kufizues i përbashkët (Redis).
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

    def acquire(self, key: str, now: float | None = None) -> float | None:
        """Kontrollon dhe zë një vend në të njëjtin hap; kthen biletën ose None kur s'ka vend.

        Pa asnjë `await` mes kontrollit dhe regjistrimit, ndaj kërkesat paralele në të
        njëjtin proces s'mund ta kalojnë kufirin. Liroje me `release` kur veprimi dështon.
        """
        now = time.monotonic() if now is None else now
        if not self.allowed(key, now):
            return None
        self.record(key, now)
        return now

    def release(self, key: str, ticket: float) -> None:
        """Kthen vendin e zënë me `acquire` (veprimi dështoi, s'duhet numëruar)."""
        hits = self._hits.get(key)
        if hits is not None and ticket in hits:
            hits.remove(ticket)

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
