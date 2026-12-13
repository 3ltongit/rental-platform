from typing import Annotated

from fastapi import Depends

from rental.core.database import SessionDep
from rental.modules.staff.repository import StaffRepository
from rental.modules.staff.service import StaffService


def get_staff_service(session: SessionDep) -> StaffService:
    return StaffService(StaffRepository(session))


StaffServiceDep = Annotated[StaffService, Depends(get_staff_service)]
