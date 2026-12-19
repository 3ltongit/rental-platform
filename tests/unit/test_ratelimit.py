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
