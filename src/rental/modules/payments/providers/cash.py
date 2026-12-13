from decimal import Decimal

from rental.modules.payments.providers.base import PaymentInit


class CashProvider:
    """Pagesë në dorëzim: nuk ka redirect, rezervimi konfirmohet nga stafi."""

    name = "cash"

    async def start_payment(
        self, booking_reference: str, amount: Decimal, currency: str
    ) -> PaymentInit:
        return PaymentInit(redirect_url=None, provider_reference=f"CASH-{booking_reference}")

    async def verify_callback(self, payload: dict[str, str]) -> bool:
        return True
