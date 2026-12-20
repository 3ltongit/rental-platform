"""Proof-of-work i rezervimit publik (core/pow.py)."""

import json

from rental.core import pow as proof_of_work
from rental.core.pow import ReplayGuard

SECRET = "s" * 40
NOW = 1_800_000_000.0


def _solved(max_number: int = 500) -> tuple[dict[str, object], str]:
    challenge = proof_of_work.create_challenge(SECRET, max_number, now=NOW)
    return challenge, proof_of_work.solve(challenge)


def test_valid_solution_is_accepted_once() -> None:
    _, payload = _solved()
    guard = ReplayGuard()
    assert proof_of_work.verify(SECRET, payload, guard, now=NOW + 10)
    assert not proof_of_work.verify(SECRET, payload, guard, now=NOW + 11)  # e përdorur


def test_wrong_number_is_rejected_and_not_consumed() -> None:
    _, payload = _solved()
    data = json.loads(payload)
    wrong = json.dumps({**data, "number": data["number"] + 1})
    guard = ReplayGuard()
    assert not proof_of_work.verify(SECRET, wrong, guard, now=NOW)
    assert proof_of_work.verify(SECRET, payload, guard, now=NOW)  # e sakta vlen ende


def test_forged_challenge_is_rejected() -> None:
    """Një bot s'mund ta shpikë vetë një sfidë të lehtë: nënshkrimi s'përputhet."""
    forged = proof_of_work.create_challenge("tjeter" * 8, 1, now=NOW)
    assert not proof_of_work.verify(SECRET, proof_of_work.solve(forged), ReplayGuard(), now=NOW)


def test_expired_solution_is_rejected() -> None:
    _, payload = _solved()
    late = NOW + proof_of_work.TTL_SECONDS + 1
    assert not proof_of_work.verify(SECRET, payload, ReplayGuard(), now=late)


def test_garbage_is_rejected() -> None:
    for payload in ("", "{}", "[]", "not json", '{"salt": "x", "number": "a"}'):
        assert not proof_of_work.verify(SECRET, payload, ReplayGuard(), now=NOW)


def test_used_solutions_are_forgotten_after_expiry() -> None:
    guard = ReplayGuard()
    assert guard.use("a", expires=NOW + 5, now=NOW)
    assert guard.use("b", expires=NOW + 100, now=NOW + 10)  # "a" skadoi dhe fshihet
    assert list(guard._used) == ["b"]
