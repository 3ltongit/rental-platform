from rental.modules.staff.auth import LoginThrottle

LIMITS = {"pair": 5, "ip": 20, "email": 50}


def keys(email: str, ip: str) -> dict[str, str]:
    return {"pair": f"{email}|{ip}", "ip": ip, "email": email}


def test_five_failures_block_the_same_email_from_the_same_ip() -> None:
    throttle = LoginThrottle(LIMITS, window=900)
    for _ in range(5):
        throttle.fail(keys("pronari@k.al", "1.1.1.1"), now=0)
    assert throttle.is_blocked(keys("pronari@k.al", "1.1.1.1"), now=1)


def test_attacker_cannot_lock_the_owner_out_from_another_ip() -> None:
    """Më parë: 5 prova nga kudo e bllokonin email-in për të gjithë."""
    throttle = LoginThrottle(LIMITS, window=900)
    for _ in range(5):
        throttle.fail(keys("pronari@k.al", "6.6.6.6"), now=0)
    assert not throttle.is_blocked(keys("pronari@k.al", "1.1.1.1"), now=1)


def test_one_ip_trying_many_accounts_is_blocked() -> None:
    throttle = LoginThrottle(LIMITS, window=900)
    for i in range(20):
        throttle.fail(keys(f"u{i}@k.al", "6.6.6.6"), now=0)
    assert throttle.is_blocked(keys("tjeter@k.al", "6.6.6.6"), now=1)
    assert not throttle.is_blocked(keys("tjeter@k.al", "1.1.1.1"), now=1)


def test_distributed_attack_on_one_account_is_blocked() -> None:
    throttle = LoginThrottle(LIMITS, window=900)
    for i in range(50):
        throttle.fail(keys("pronari@k.al", f"10.0.0.{i}"), now=0)
    assert throttle.is_blocked(keys("pronari@k.al", "1.1.1.1"), now=1)


def test_block_expires_and_success_resets() -> None:
    throttle = LoginThrottle(LIMITS, window=900)
    k = keys("arta@k.al", "1.1.1.1")
    for _ in range(5):
        throttle.fail(k, now=0)
    assert not throttle.is_blocked(k, now=900)
    for _ in range(4):
        throttle.fail(k, now=1000)
    throttle.reset(k)
    throttle.fail(k, now=1001)
    assert not throttle.is_blocked(k, now=1002)
