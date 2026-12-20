"""Fotot e makinave: ruajtja në disk, validimi dhe shërbimi."""

import io
from pathlib import Path

import pytest
from fastapi import UploadFile

from rental.core.exceptions import DomainError, NotFoundError
from rental.core.imaging import ProcessedImage
from rental.core.storage import MediaStorage, detect_image_type, read_image
from rental.modules.fleet.images import MAX_IMAGES_PER_CAR, CarImageService
from rental.modules.fleet.models import CarImage
from rental.modules.fleet.schemas import CarImageRead, CarImageUpdate

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 100


# ---------------------------------------------------------------- Validimi


@pytest.mark.parametrize(("data", "ext"), [(JPEG, "jpg"), (PNG, "png"), (WEBP, "webp")])
def test_image_type_is_detected_from_content(data: bytes, ext: str) -> None:
    assert detect_image_type(data) == ext


@pytest.mark.parametrize(
    "data",
    [b"<svg onload=alert(1)>", b"%PDF-1.7", b"GIF89a", b"RIFF\x00\x00\x00\x00WAVE", b"MZ\x90"],
)
def test_other_files_are_rejected(data: bytes) -> None:
    assert detect_image_type(data) is None


def _upload(data: bytes, filename: str = "foto.jpg") -> UploadFile:
    return UploadFile(io.BytesIO(data), filename=filename)


async def test_read_image_ignores_filename_and_uses_content() -> None:
    # Emri thotë .jpg, përmbajtja është PNG -> besohet përmbajtja.
    assert await read_image(_upload(PNG, "foto.jpg"), 1000) == (PNG, "png")


async def test_read_image_rejects_disguised_file() -> None:
    with pytest.raises(DomainError, match="JPEG, PNG ose WebP"):
        await read_image(_upload(b"<?php system($_GET['c']); ?>", "foto.jpg"), 1000)


async def test_read_image_enforces_size_limit() -> None:
    with pytest.raises(DomainError, match="shumë e madhe"):
        await read_image(_upload(JPEG + b"\x00" * 2000), 1000)


async def test_read_image_rejects_empty_file() -> None:
    with pytest.raises(DomainError, match="bosh"):
        await read_image(_upload(b""), 1000)


# ---------------------------------------------------------------- Ruajtja në disk


async def test_storage_saves_with_generated_name_and_deletes(tmp_path: Path) -> None:
    storage = MediaStorage(tmp_path)
    path = await storage.save("cars/7", JPEG, "jpg")
    assert path.startswith("cars/7/") and path.endswith(".jpg")
    assert (tmp_path / path).read_bytes() == JPEG
    await storage.delete(path)
    assert not (tmp_path / path).exists()
    await storage.delete(path)  # fshirja e dytë nuk dështon


async def test_storage_refuses_paths_outside_media_dir(tmp_path: Path) -> None:
    storage = MediaStorage(tmp_path / "media")
    with pytest.raises(ValueError, match="jashtë"):
        await storage.delete("../../etc/passwd")


# ---------------------------------------------------------------- Shërbimi


class FakeImageRepository:
    def __init__(self, *, fail_on_save: bool = False) -> None:
        self.car_ids = {1}
        self.images: dict[int, CarImage] = {}
        self.fail_on_save = fail_on_save

    async def car_exists(self, car_id: int) -> bool:
        return car_id in self.car_ids

    async def count(self, car_id: int) -> int:
        return sum(1 for i in self.images.values() if i.car_id == car_id)

    async def get(self, car_id: int, image_id: int) -> CarImage | None:
        image = self.images.get(image_id)
        return image if image is not None and image.car_id == car_id else None

    async def save(self, image: CarImage) -> CarImage:
        if self.fail_on_save:
            raise RuntimeError("databaza ra")
        if image.id is None:
            image.id = len(self.images) + 1
        self.images[image.id] = image
        return image

    async def delete(self, image: CarImage) -> None:
        del self.images[image.id]


PROCESSED = ProcessedImage(full=b"FULL", thumb=b"THUMB", width=1920, height=1080)


def _service(tmp_path: Path, repo: FakeImageRepository | None = None) -> CarImageService:
    return CarImageService(repo or FakeImageRepository(), MediaStorage(tmp_path))


async def test_add_image_saves_file_and_appends_to_gallery(tmp_path: Path) -> None:
    service = _service(tmp_path)
    first = await service.add(1, PROCESSED, alt={"sq": "Para"}, sort_order=None)
    second = await service.add(1, PROCESSED, alt=None, sort_order=None)
    assert (first.sort_order, second.sort_order) == (0, 1)  # të rejat shkojnë në fund
    assert (tmp_path / first.path).read_bytes() == b"FULL"
    assert (tmp_path / first.thumb_path).read_bytes() == b"THUMB"
    read = CarImageRead.model_validate(first)
    assert (read.url, read.thumb_url) == (f"/media/{first.path}", f"/media/{first.thumb_path}")
    assert (read.width, read.height) == (1920, 1080)


async def test_add_image_to_missing_car(tmp_path: Path) -> None:
    with pytest.raises(NotFoundError):
        await _service(tmp_path).add(99, PROCESSED, alt=None, sort_order=None)
    assert list(tmp_path.iterdir()) == []  # asnjë skedar në disk


async def test_failed_database_save_removes_file(tmp_path: Path) -> None:
    service = _service(tmp_path, FakeImageRepository(fail_on_save=True))
    with pytest.raises(RuntimeError):
        await service.add(1, PROCESSED, alt=None, sort_order=None)
    assert list((tmp_path / "cars" / "1").iterdir()) == []  # pa skedarë jetimë


async def test_failed_thumbnail_save_removes_full_image(tmp_path: Path) -> None:
    class ThumbFails(MediaStorage):
        async def save(self, folder: str, data: bytes, extension: str) -> str:
            if data == PROCESSED.thumb:
                raise OSError("disku u mbush")
            return await super().save(folder, data, extension)

    service = CarImageService(FakeImageRepository(), ThumbFails(tmp_path))
    with pytest.raises(OSError, match="disku"):
        await service.add(1, PROCESSED, alt=None, sort_order=None)
    assert list((tmp_path / "cars" / "1").iterdir()) == []  # edhe foto e plotë u fshi


async def test_failed_write_leaves_no_partial_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_replace(src: object, dst: object) -> None:
        raise OSError("riemërtimi dështoi")

    monkeypatch.setattr("rental.core.storage.os.replace", broken_replace)
    with pytest.raises(OSError):
        await MediaStorage(tmp_path).save("cars/1", JPEG, "jpg")
    assert list((tmp_path / "cars" / "1").iterdir()) == []  # as skedari, as .tmp


async def test_gallery_size_is_limited(tmp_path: Path) -> None:
    repo = FakeImageRepository()
    for i in range(MAX_IMAGES_PER_CAR):
        repo.images[i + 1] = CarImage(
            id=i + 1, car_id=1, path=f"x{i}.webp", thumb_path=f"t{i}.webp", sort_order=i
        )
    with pytest.raises(DomainError, match="deri në"):
        await _service(tmp_path, repo).add(1, PROCESSED, alt=None, sort_order=None)


async def test_update_image_order_and_alt(tmp_path: Path) -> None:
    service = _service(tmp_path)
    image = await service.add(1, PROCESSED, alt=None, sort_order=None)
    await service.update(
        1, image.id, CarImageUpdate.model_validate({"sort_order": 5, "alt": {"sq": "Brenda"}})
    )
    assert (image.sort_order, image.alt) == (5, {"sq": "Brenda"})


async def test_delete_image_removes_row_then_files_separately(tmp_path: Path) -> None:
    """Skedarët s'preken derisa rruga të thërrasë delete_files (pas commit-it)."""
    repo = FakeImageRepository()
    service = _service(tmp_path, repo)
    image = await service.add(1, PROCESSED, alt=None, sort_order=None)
    paths = await service.delete(1, image.id)
    assert repo.images == {}
    assert paths == [image.path, image.thumb_path]
    assert all((tmp_path / p).exists() for p in paths)  # commit-i mund të dështojë ende
    await service.delete_files(paths)
    assert not any((tmp_path / p).exists() for p in paths)


async def test_image_of_another_car_is_not_found(tmp_path: Path) -> None:
    repo = FakeImageRepository()
    repo.car_ids.add(2)
    service = _service(tmp_path, repo)
    image = await service.add(1, PROCESSED, alt=None, sort_order=None)
    with pytest.raises(NotFoundError):
        await service.delete(2, image.id)
