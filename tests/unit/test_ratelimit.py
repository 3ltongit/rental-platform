from rental.core import ratelimit
from rental.core.ratelimit import RateLimiter


def test_allows_up_to_limit_within_window() -> None:
    limiter = RateLimiter(2, window=3600)
    for t in (0.0, 10.0):
        assert limiter.allowed("ip:1", now=t)
        limiter.record("ip:1", now=t)
    assert not limiter.allowed("ip:1", now=20)
    assert limiter.allowed("ip:2", now=20)  # çelësat janë të pavarur


def test_old_hits_expire_after_window() -> None:
    limiter = RateLimiter(1, window=3600)
    limiter.record("ip:1", now=0)
    assert not limiter.allowed("ip:1", now=3599)
    assert limiter.allowed("ip:1", now=3600)


def test_checking_does_not_count() -> None:
    limiter = RateLimiter(1, window=60)
    for _ in range(5):
        assert limiter.allowed("ip:1", now=0)


def test_inactive_keys_are_pruned() -> None:
    limiter = RateLimiter(5, window=60)
    for i in range(ratelimit._PRUNE_EVERY - 1):
        limiter.record(f"ip:{i}", now=0)
    limiter.record("ip:new", now=120)  # kaloi dritarja: të vjetrat fshihen
    assert list(limiter._hits) == ["ip:new"]


def test_acquire_checks_and_records_in_one_step() -> None:
    limiter = RateLimiter(2, window=60)
    assert limiter.acquire("ip:1", now=0) is not None
    assert limiter.acquire("ip:1", now=1) is not None
    assert limiter.acquire("ip:1", now=2) is None  # s'ka vend: s'regjistrohet asgjë
    assert len(limiter._hits["ip:1"]) == 2


def test_release_returns_the_slot() -> None:
    limiter = RateLimiter(1, window=60)
    ticket = limiter.acquire("ip:1", now=0)
    assert ticket is not None
    limiter.release("ip:1", ticket)
    assert limiter.acquire("ip:1", now=1) is not None
    limiter.release("ip:unknown", 5.0)  # pa efekt për çelës të panjohur
