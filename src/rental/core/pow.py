"""Proof-of-work kundër botëve te rezervimi publik (si ALTCHA, pa palë të treta, pa cookies).

Serveri zgjedh një numër të fshehtë `n` (0…max_number) dhe i jep shfletuesit `salt` dhe
`challenge = SHA-256(salt + n)`, të nënshkruar me HMAC. Shfletuesi provon numrat me radhë
derisa gjen `n` (mesatarisht max_number/2 hash-e: rreth një sekondë), dhe e dërgon me
formularin. Kontrolli në server është një hash dhe një HMAC.

Për një njeri kjo s'ndihet (zgjidhet ndërsa plotëson formularin); për një bot që dërgon mijëra
rezervime, çdo rezervim kushton CPU. Çdo zgjidhje vlen një herë dhe skadon (`TTL`).
"""

import hashlib
import hmac
import json
import secrets
import time
from typing import Any

# Sa kohë vlen një sfidë: formulari mund të plotësohet ngadalë.
TTL_SECONDS = 2 * 3600


def _key(secret: str) -> bytes:
    # Çelës i veçantë nga RENTAL_SECRET_KEY: s'përzihet me cookie-t e panelit.
    return hmac.new(secret.encode(), b"booking-pow", hashlib.sha256).digest()


def _sign(secret: str, challenge: str) -> str:
    return hmac.new(_key(secret), challenge.encode(), hashlib.sha256).hexdigest()


def _hash(salt: str, number: int) -> str:
    return hashlib.sha256(f"{salt}{number}".encode()).hexdigest()


def create_challenge(secret: str, max_number: int, now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    salt = f"{secrets.token_hex(12)}?expires={int(now) + TTL_SECONDS}"
    challenge = _hash(salt, secrets.randbelow(max_number + 1))
    return {
        "algorithm": "SHA-256",
        "salt": salt,
        "challenge": challenge,
        "maxnumber": max_number,
        "signature": _sign(secret, challenge),
    }


def solve(challenge: dict[str, Any]) -> str:
    """Zgjidhja si në shfletues (për testet dhe klientët e API-së në Python)."""
    for number in range(int(challenge["maxnumber"]) + 1):
        if _hash(challenge["salt"], number) == challenge["challenge"]:
            return json.dumps({**challenge, "number": number})
    raise ValueError("Sfida s'ka zgjidhje.")


class ReplayGuard:
    """Zgjidhjet e përdorura (në memorie, një proces): një zgjidhje = një rezervim."""

    def __init__(self) -> None:
        self._used: dict[str, float] = {}

    def use(self, challenge: str, expires: float, now: float) -> bool:
        for stale in [c for c, exp in self._used.items() if exp <= now]:
            del self._used[stale]
        if challenge in self._used:
            return False
        self._used[challenge] = expires
        return True


def verify(secret: str, payload: str, guard: ReplayGuard, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    try:
        data = json.loads(payload)
        salt, challenge = str(data["salt"]), str(data["challenge"])
        signature, number = str(data["signature"]), int(data["number"])
        expires = float(salt.rsplit("?expires=", 1)[1])
    except (ValueError, KeyError, IndexError, TypeError):
        return False
    return (
        expires > now
        and hmac.compare_digest(signature, _sign(secret, challenge))
        and hmac.compare_digest(_hash(salt, number), challenge)
        and guard.use(challenge, expires, now)  # e fundit: vetëm zgjidhjet e sakta "harxhohen"
    )
