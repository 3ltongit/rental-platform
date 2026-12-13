from rental.modules.payments.providers.base import PaymentProvider
from rental.modules.payments.providers.cash import CashProvider

_PROVIDERS: dict[str, type[PaymentProvider]] = {
    "cash": CashProvider,
    # "bank_pos": BankPosProvider,   # POS virtual i bankës së klientit
    # "paypal": PayPalProvider,
}


def get_provider(name: str) -> PaymentProvider:
    try:
        return _PROVIDERS[name]()
    except KeyError as exc:
        raise ValueError(f"Ofrues pagesash i panjohur: {name}") from exc
