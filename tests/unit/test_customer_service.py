import pytest

from rental.core.exceptions import DomainError
from rental.modules.customers.models import Customer
from rental.modules.customers.schemas import CustomerIn
from rental.modules.customers.service import CustomerService
from tests.unit.fakes import FakeCustomerRepository


def _data(email: str = "Arta@Example.com") -> CustomerIn:
    return CustomerIn(email=email, full_name="Arta Hoxha", phone="+355691234567")


async def test_new_customer_gets_lowercase_email_and_default_language() -> None:
    customer = await CustomerService(FakeCustomerRepository(), "sq").get_or_create(_data())
    assert (customer.email, customer.language) == ("arta@example.com", "sq")


async def test_returning_customer_is_recognised_by_email() -> None:
    service = CustomerService(FakeCustomerRepository(), "sq")
    first = await service.get_or_create(_data())
    second = await service.get_or_create(_data("ARTA@example.com"))
    assert first is second


async def test_blacklisted_customer_cannot_book() -> None:
    repo = FakeCustomerRepository()
    await repo.add_or_get(
        Customer(
            email="arta@example.com", full_name="A", phone="1", language="sq", is_blacklisted=True
        )
    )
    with pytest.raises(DomainError):
        await CustomerService(repo, "sq").get_or_create(_data())
