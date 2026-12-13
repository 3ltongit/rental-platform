"""Ndërfaqja e përbashkët e ofruesve të pagesave.

Çdo klient mund të ketë bankë/ofrues tjetër; pjesa tjetër e kodit
njeh vetëm këtë ndërfaqe.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True)
class PaymentInit:
    redirect_url: str | None  # ku dërgohet klienti (None = pa pagesë online)
    provider_reference: str


class PaymentProvider(Protocol):
    name: str

    async def start_payment(
        self, booking_reference: str, amount: Decimal, currency: str
    ) -> PaymentInit: ...

    async def verify_callback(self, payload: dict[str, str]) -> bool: ...
