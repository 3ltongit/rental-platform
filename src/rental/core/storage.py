"""Ruajtja e skedarëve të ngarkuar (fotot) në disk, nën `RENTAL_MEDIA_DIR`.

Skedarët shërbehen te `/media/<path>`. Emrat i gjeneron serveri (uuid), kurrë
nga përdoruesi, prandaj s'ka rrezik path traversal. Për S3 më vonë mjafton
një klasë tjetër me të njëjtat metoda.
"""

import asyncio
import os
import uuid
from pathlib import Path

from fastapi import UploadFile

from rental.core.exceptions import DomainError

MEDIA_URL_PREFIX = "/media/"

# Bajtet e para ("magic bytes") -> prapashtesa. Header-i Content-Type nuk besohet.
_IMAGE_SIGNATURES: tuple[tuple[bytes, int, str], ...] = (
    (b"\xff\xd8\xff", 0, "jpg"),
    (b"\x89PNG\r\n\x1a\n", 0, "png"),
    (b"WEBP", 8, "webp"),  # RIFF....WEBP
)


def detect_image_type(data: bytes) -> str | None:
    for signature, offset, extension in _IMAGE_SIGNATURES:
        if data[offset : offset + len(signature)] == signature:
            if extension == "webp" and not data.startswith(b"RIFF"):
                continue
            return extension
    return None


async def read_image(upload: UploadFile, max_bytes: int) -> tuple[bytes, str]:
    """Lexon skedarin me kufi madhësie dhe kthen (bajtet, prapashtesën)."""
    data = await upload.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise DomainError(f"Foto është shumë e madhe (maks. {max_bytes // 1_000_000} MB).")
    if not data:
        raise DomainError("Skedari është bosh.")
    extension = detect_image_type(data)
    if extension is None:
        raise DomainError("Lejohen vetëm foto JPEG, PNG ose WebP.")
    return data, extension


class MediaStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    async def save(self, folder: str, data: bytes, extension: str) -> str:
        """Ruan skedarin dhe kthen path-in relativ (p.sh. "cars/7/3f2a....jpg")."""
        relative = f"{folder}/{uuid.uuid4().hex}.{extension}"
        target = self._resolve(relative)
        await asyncio.to_thread(_write_atomically, target, data)
        return relative

    async def delete(self, relative: str) -> None:
        await asyncio.to_thread(self._resolve(relative).unlink, missing_ok=True)

    def _resolve(self, relative: str) -> Path:
        target = (self.root / relative).resolve()
        if not target.is_relative_to(self.root):  # mbrojtje shtesë
            raise ValueError(f"Path jashtë dosjes media: {relative}")
        return target


def _write_atomically(target: Path, data: bytes) -> None:
    """Shkruan te një skedar i përkohshëm dhe e riemërton: /media s'shërben kurrë një foto
    të shkruar përgjysmë, dhe një shkrim i dështuar s'lë skedarin përfundimtar."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def media_url(relative: str) -> str:
    return MEDIA_URL_PREFIX + relative
