"""Galeria e fotove të makinave."""

from collections.abc import Sequence
from typing import Protocol

from rental.core.exceptions import DomainError, NotFoundError
from rental.core.imaging import ProcessedImage
from rental.core.storage import MediaStorage
from rental.modules.fleet.models import CarImage
from rental.modules.fleet.schemas import CarImageUpdate

MAX_IMAGES_PER_CAR = 30


class CarImageRepositoryProtocol(Protocol):
    async def car_exists(self, car_id: int) -> bool: ...
    async def count(self, car_id: int) -> int: ...
    async def list_for_car(self, car_id: int) -> Sequence[CarImage]: ...
    async def get(self, car_id: int, image_id: int) -> CarImage | None: ...
    async def save(self, image: CarImage) -> CarImage: ...
    async def delete(self, image: CarImage) -> None: ...


class CarImageService:
    def __init__(self, repo: CarImageRepositoryProtocol, storage: MediaStorage) -> None:
        self.repo = repo
        self.storage = storage

    async def add(
        self,
        car_id: int,
        processed: ProcessedImage,
        *,
        alt: dict[str, str] | None,
        sort_order: int | None,
    ) -> CarImage:
        if not await self.repo.car_exists(car_id):
            raise NotFoundError("Autovetura nuk u gjet.")
        count = await self.repo.count(car_id)
        if count >= MAX_IMAGES_PER_CAR:
            raise DomainError(f"Një autoveturë mund të ketë deri në {MAX_IMAGES_PER_CAR} foto.")

        folder = f"cars/{car_id}"
        saved: list[str] = []
        try:
            path = await self.storage.save(folder, processed.full, processed.extension)
            saved.append(path)
            thumb_path = await self.storage.save(folder, processed.thumb, processed.extension)
            saved.append(thumb_path)
            image = CarImage(
                car_id=car_id,
                path=path,
                thumb_path=thumb_path,
                width=processed.width,
                height=processed.height,
                alt=alt,
                # Pa renditje: shkon e fundit.
                sort_order=sort_order if sort_order is not None else count,
            )
            return await self.repo.save(image)
        except Exception:
            # Mos lër skedarë jetimë në disk: as kur dështon thumbnail-i, as databaza.
            for saved_path in saved:
                await self.storage.delete(saved_path)
            raise

    async def update(self, car_id: int, image_id: int, data: CarImageUpdate) -> CarImage:
        image = await self._get(car_id, image_id)
        for field, value in data.changes().items():
            setattr(image, field, value)
        return await self.repo.save(image)

    async def set_main(self, car_id: int, image_id: int) -> None:
        """Foto e zgjedhur del e para; të tjerat ruajnë renditjen mes tyre."""
        main = await self._get(car_id, image_id)
        others = [i for i in await self.repo.list_for_car(car_id) if i.id != main.id]
        for position, image in enumerate([main, *others]):
            image.sort_order = position
            await self.repo.save(image)

    async def delete(self, car_id: int, image_id: int) -> list[str]:
        """Heq foton nga databaza dhe kthen skedarët që duhen fshirë me `delete_files`.

        Skedarët fshihen PAS commit-it (BackgroundTasks te rruga): nëse commit-i dështon,
        foto mbetet në galeri me skedarët e saj, në vend që të tregonte skedarë që s'janë.
        """
        image = await self._get(car_id, image_id)
        await self.repo.delete(image)
        return [image.path, image.thumb_path]

    async def delete_files(self, paths: Sequence[str]) -> None:
        for path in paths:
            await self.storage.delete(path)

    async def _get(self, car_id: int, image_id: int) -> CarImage:
        image = await self.repo.get(car_id, image_id)
        if image is None:
            raise NotFoundError("Foto nuk u gjet.")
        return image
