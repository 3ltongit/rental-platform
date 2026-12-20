import asyncio
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Protocol

from pwdlib import PasswordHash

from rental.core.exceptions import ConflictError, DomainError, ForbiddenError, NotFoundError
from rental.modules.staff.models import Staff

_hasher = PasswordHash.recommended()  # Argon2id
# Hash i një fjalëkalimi të rastit: përdoret kur email-i s'ekziston, që koha e
# përgjigjes të jetë e njëjtë (s'zbulohet nëse llogaria ekziston).
_DUMMY_HASH = _hasher.hash("fjalekalim-qe-nuk-perdoret-kurre")
MIN_PASSWORD_LENGTH = 10

# Argon2 zgjat ~150 ms CPU. Në event loop do ta bllokonte gjithë serverin (një proces) për
# çdo provë hyrjeje; këtu ekzekutohet në thread, të shumtën 2 njëherësh, që një valë provash
# të mos zërë as gjithë CPU-në.
_HASH_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="argon2")


async def _off_loop[T](func: Callable[..., T], *args: str) -> T:
    return await asyncio.get_running_loop().run_in_executor(_HASH_EXECUTOR, func, *args)


async def hash_password(password: str) -> str:
    return await _off_loop(_hasher.hash, password)


async def verify_password(password: str, password_hash: str) -> bool:
    return await _off_loop(_hasher.verify, password, password_hash)


class StaffRepositoryProtocol(Protocol):
    async def get(self, staff_id: int) -> Staff | None: ...
    async def get_by_email(self, email: str) -> Staff | None: ...
    async def save(self, staff: Staff) -> Staff: ...
    async def list_all(self) -> Sequence[Staff]: ...
    async def count_active_superusers(self) -> int: ...


def _normalize_email(email: str) -> str:
    return email.strip().lower()


class StaffService:
    def __init__(self, repo: StaffRepositoryProtocol) -> None:
        self.repo = repo

    async def create(
        self, email: str, full_name: str, password: str, *, is_superuser: bool = False
    ) -> Staff:
        email = _normalize_email(email)
        if "@" not in email:
            raise DomainError("Email-i nuk është i vlefshëm.")
        if len(password) < MIN_PASSWORD_LENGTH:
            raise DomainError(f"Fjalëkalimi duhet të ketë të paktën {MIN_PASSWORD_LENGTH} shenja.")
        if await self.repo.get_by_email(email):
            raise ConflictError(f"Ekziston tashmë një llogari për {email}.")
        staff = Staff(
            email=email,
            full_name=full_name.strip(),
            password_hash=await hash_password(password),
            is_active=True,
            is_superuser=is_superuser,
            session_version=1,
        )
        return await self.repo.save(staff)

    async def authenticate(self, email: str, password: str, *, now: datetime) -> Staff | None:
        """Kthen punonjësin aktiv nëse fjalëkalimi është i saktë, përndryshe None."""
        staff = await self.repo.get_by_email(_normalize_email(email))
        if staff is None:
            await verify_password(password, _DUMMY_HASH)  # e njëjta kohë si kur ekziston
            return None
        valid, new_hash = await _off_loop(_hasher.verify_and_update, password, staff.password_hash)
        if not valid or not staff.is_active:
            return None
        if new_hash:  # parametrat e Argon2 u forcuan që nga hash-i i vjetër
            staff.password_hash = new_hash
        staff.last_login_at = now
        return await self.repo.save(staff)

    async def get_active(self, staff_id: int, session_version: int) -> Staff | None:
        staff = await self.repo.get(staff_id)
        if staff is None or not staff.is_active or staff.session_version != session_version:
            return None
        return staff

    async def list_all(self) -> Sequence[Staff]:
        return await self.repo.list_all()

    async def get(self, staff_id: int) -> Staff:
        staff = await self.repo.get(staff_id)
        if staff is None:
            raise NotFoundError("Llogaria nuk u gjet.")
        return staff

    async def update(
        self,
        staff_id: int,
        *,
        full_name: str,
        is_superuser: bool,
        is_active: bool,
        by: Staff,
    ) -> Staff:
        """Vetëm superuseri. S'mund të ulë/çaktivizojë veten; mbetet gjithmonë një superuser."""
        if not by.is_superuser:
            raise ForbiddenError("Vetëm superuseri menaxhon llogaritë.")
        staff = await self.get(staff_id)
        if staff.id == by.id and (not is_superuser or not is_active):
            raise DomainError("S'mund ta çaktivizoni apo t'ia hiqni vetes rolin e superuserit.")
        losing_superuser = (
            staff.is_superuser and staff.is_active and not (is_superuser and is_active)
        )
        if losing_superuser and await self.repo.count_active_superusers() <= 1:
            raise DomainError("Duhet të mbetet të paktën një superuser aktiv.")
        if len(full_name.strip()) < 2:
            raise DomainError("Emri është shumë i shkurtër.")
        if staff.is_active and not is_active:
            staff.session_version += 1  # del menjëherë nga paneli
        staff.full_name = full_name.strip()
        staff.is_superuser = is_superuser
        staff.is_active = is_active
        return await self.repo.save(staff)

    async def end_sessions(self, staff_id: int) -> None:
        """Dalja: çdo cookie e lëshuar më parë për këtë llogari s'vlen më."""
        staff = await self.get(staff_id)
        staff.session_version += 1
        await self.repo.save(staff)

    async def change_own_password(
        self, staff_id: int, current_password: str, new_password: str
    ) -> Staff:
        staff = await self.get(staff_id)
        if not await verify_password(current_password, staff.password_hash):
            raise DomainError("Fjalëkalimi aktual nuk është i saktë.")
        return await self.set_password(staff_id, new_password)

    async def set_password(self, staff_id: int, password: str) -> Staff:
        if len(password) < MIN_PASSWORD_LENGTH:
            raise DomainError(f"Fjalëkalimi duhet të ketë të paktën {MIN_PASSWORD_LENGTH} shenja.")
        staff = await self.repo.get(staff_id)
        if staff is None:
            raise DomainError("Llogaria nuk u gjet.")
        staff.password_hash = await hash_password(password)
        staff.session_version += 1  # nxjerr jashtë sesionet e tjera
        return await self.repo.save(staff)
