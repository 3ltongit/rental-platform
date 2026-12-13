"""Administrimi i katalogut të shtesave (karrige fëmije, GPS, sigurim i plotë...)."""

from collections.abc import Sequence
from typing import Protocol

from rental.core.exceptions import ConflictError, NotFoundError
from rental.modules.bookings.models import Extra
from rental.modules.bookings.schemas import ExtraCreate, ExtraUpdate


class ExtraRepositoryProtocol(Protocol):
    async def get(self, extra_id: int) -> Extra | None: ...
    async def list_active(self) -> Sequence[Extra]: ...
    async def list_all(self) -> Sequence[Extra]: ...
    async def exists_code(self, code: str) -> bool: ...
    async def save(self, extra: Extra) -> Extra: ...


class ExtraService:
    def __init__(self, repo: ExtraRepositoryProtocol) -> None:
        self.repo = repo

    async def list_active(self) -> Sequence[Extra]:
        return await self.repo.list_active()

    async def list_all(self) -> Sequence[Extra]:
        return await self.repo.list_all()

    async def get(self, extra_id: int) -> Extra:
        return await self._get(extra_id)

    async def _get(self, extra_id: int) -> Extra:
        extra = await self.repo.get(extra_id)
        if extra is None:
            raise NotFoundError("Shtesa nuk u gjet.")
        return extra

    async def create(self, data: ExtraCreate) -> Extra:
        if await self.repo.exists_code(data.code):
            raise ConflictError(f"Shtesa me kod '{data.code}' ekziston tashmë.")
        return await self.repo.save(Extra(**data.model_dump(), is_active=True))

    async def update(self, extra_id: int, data: ExtraUpdate) -> Extra:
        extra = await self.repo.get(extra_id)
        if extra is None:
            raise NotFoundError("Shtesa nuk u gjet.")
        changes = data.changes()
        new_code = changes.get("code")
        if new_code and new_code != extra.code and await self.repo.exists_code(new_code):
            raise ConflictError(f"Shtesa me kod '{new_code}' ekziston tashmë.")
        for field, value in changes.items():
            setattr(extra, field, value)
        # Ndryshimi i çmimit nuk prek rezervimet ekzistuese: ato kanë çmimin e ngrirë.
        return await self.repo.save(extra)
