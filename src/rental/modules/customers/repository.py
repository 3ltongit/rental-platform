from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from rental.modules.customers.models import Customer


class CustomerRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_email(self, email: str) -> Customer | None:
        result: Customer | None = await self.session.scalar(
            select(Customer).where(Customer.email == email)
        )
        return result

    async def add_or_get(self, customer: Customer) -> Customer:
        """Shton klientin; nëse dikush e shtoi njëkohësisht (i njëjti email), kthen atë.

        ON CONFLICT DO NOTHING pret që transaksioni tjetër të mbarojë, pa gabim 500.
        """
        inserted = await self.session.scalar(
            insert(Customer)
            .values(
                email=customer.email,
                full_name=customer.full_name,
                phone=customer.phone,
                country=customer.country,
                language=customer.language,
                is_blacklisted=customer.is_blacklisted,
            )
            .on_conflict_do_nothing(index_elements=[Customer.email])
            .returning(Customer.id)
        )
        if inserted is None:
            existing = await self.get_by_email(customer.email)
            assert existing is not None  # noqa: S101 - konflikti do të thotë që ekziston
            return existing
        stored = await self.session.get(Customer, inserted)
        assert stored is not None  # noqa: S101
        return stored
