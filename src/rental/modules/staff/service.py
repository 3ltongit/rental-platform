from datetime import datetime
from typing import Protocol

from pwdlib import PasswordHash

from rental.core.exceptions import ConflictError, DomainError
from rental.modules.staff.models import Staff

_hasher = PasswordHash.recommended()  # Argon2id
# Hash i një fjalëkalimi të rastit: përdoret kur email-i s'ekziston, që koha e
# përgjigjes të jetë e njëjtë (s'zbulohet nëse llogaria ekziston).
_DUMMY_HASH = _hasher.hash("fjalekalim-qe-nuk-perdoret-kurre")
MIN_PASSWORD_LENGTH = 10


class StaffRepositoryProtocol(Protocol):
    async def get(self, staff_id: int) -> Staff | None: ...
    async def get_by_email(self, email: str) -> Staff | None: ...
    async def save(self, staff: Staff) -> Staff: ...


def _normalize_email(email: str) -> str:
    return email.strip().lower()


class StaffService:
    def __init__(self, repo: StaffRepositoryProtocol) -> None:
        self.repo = repo

    async def create(self, email: str, full_name: str, password: str) -> Staff:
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
            password_hash=_hasher.hash(password),
            is_active=True,
            session_version=1,
        )
        return await self.repo.save(staff)

    async def authenticate(self, email: str, password: str, *, now: datetime) -> Staff | None:
        """Kthen punonjësin aktiv nëse fjalëkalimi është i saktë, përndryshe None."""
        staff = await self.repo.get_by_email(_normalize_email(email))
        if staff is None:
            _hasher.verify(password, _DUMMY_HASH)  # e njëjta kohë si kur llogaria ekziston
            return None
        valid, new_hash = _hasher.verify_and_update(password, staff.password_hash)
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

    async def set_password(self, staff_id: int, password: str) -> Staff:
        if len(password) < MIN_PASSWORD_LENGTH:
            raise DomainError(f"Fjalëkalimi duhet të ketë të paktën {MIN_PASSWORD_LENGTH} shenja.")
        staff = await self.repo.get(staff_id)
        if staff is None:
            raise DomainError("Llogaria nuk u gjet.")
        staff.password_hash = _hasher.hash(password)
        staff.session_version += 1  # nxjerr jashtë sesionet e tjera
        return await self.repo.save(staff)
