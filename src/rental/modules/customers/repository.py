from sqlalchemy import select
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

    async def add(self, customer: Customer) -> Customer:
        self.session.add(customer)
        await self.session.flush()
        return customer
