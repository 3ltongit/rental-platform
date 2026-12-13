from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rental.modules.staff.models import Staff


class StaffRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, staff_id: int) -> Staff | None:
        return await self.session.get(Staff, staff_id)

    async def get_by_email(self, email: str) -> Staff | None:
        result: Staff | None = await self.session.scalar(select(Staff).where(Staff.email == email))
        return result

    async def save(self, staff: Staff) -> Staff:
        self.session.add(staff)
        await self.session.flush()
        return staff
