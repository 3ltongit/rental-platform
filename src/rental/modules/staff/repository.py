from collections.abc import Sequence

from sqlalchemy import func, select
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

    async def list_all(self) -> Sequence[Staff]:
        result = await self.session.scalars(
            select(Staff).order_by(Staff.is_active.desc(), Staff.full_name, Staff.id)
        )
        return result.all()

    async def count_active_superusers(self) -> int:
        result = await self.session.scalar(
            select(func.count()).where(Staff.is_superuser.is_(True), Staff.is_active.is_(True))
        )
        return result or 0

    async def save(self, staff: Staff) -> Staff:
        self.session.add(staff)
        await self.session.flush()
        return staff
