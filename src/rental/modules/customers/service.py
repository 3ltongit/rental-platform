from typing import Protocol

from rental.core.exceptions import DomainError
from rental.modules.customers.models import Customer
from rental.modules.customers.schemas import CustomerIn


class CustomerRepositoryProtocol(Protocol):
    async def get_by_email(self, email: str) -> Customer | None: ...
    async def add(self, customer: Customer) -> Customer: ...


class CustomerService:
    def __init__(self, repo: CustomerRepositoryProtocol, default_language: str) -> None:
        self.repo = repo
        self.default_language = default_language

    async def get_or_create(self, data: CustomerIn) -> Customer:
        """Klienti që kthehet njihet nga emaili; të dhënat e kontaktit përditësohen."""
        email = data.email.strip().lower()
        customer = await self.repo.get_by_email(email)
        if customer is None:
            customer = Customer(
                email=email,
                full_name=data.full_name,
                phone=data.phone,
                country=data.country.upper() if data.country else None,
                language=data.language or self.default_language,
                is_blacklisted=False,
            )
            return await self.repo.add(customer)
        if customer.is_blacklisted:
            # Mesazh i përgjithshëm: arsyeja është e brendshme.
            raise DomainError("Rezervimi nuk mund të kryhet. Ju lutemi kontaktoni zyrën.")
        customer.full_name = data.full_name
        customer.phone = data.phone
        if data.country:
            customer.country = data.country.upper()
        if data.language:
            customer.language = data.language
        return customer
