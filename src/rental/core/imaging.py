"""Përpunimi i fotove të ngarkuara me Pillow.

- Rrotullohen sipas orientimit EXIF (fotot e telefonit), pastaj EXIF hiqet krejt
  (GPS, modeli i telefonit, data) duke i ri-koduar.
- Zvogëlohen: një version i plotë për galerinë dhe një i vogël për listat.
- Ruhen si WebP: më të lehta se JPEG, ruajnë transparencën e PNG-ve.

Pillow punon me CPU, prandaj `process_image_async` e ekzekuton në një thread më vete.
"""

import asyncio
import io
import warnings
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

from rental.core.exceptions import DomainError

FULL_SIZE = 1920  # px, ana më e gjatë
THUMB_SIZE = 480
WEBP_QUALITY = 82
# Mbrojtje nga "decompression bomb": skedar i vogël që zbërthehet në miliarda piksele.
MAX_PIXELS = 50_000_000  # ~ 8660 x 5770; mjafton për çdo aparat fotografik
ALLOWED_FORMATS = ("JPEG", "PNG", "WEBP")
EXTENSION = "webp"


@dataclass(frozen=True)
class ProcessedImage:
    full: bytes
    thumb: bytes
    width: int
    height: int
    extension: str = EXTENSION


def process_image(data: bytes) -> ProcessedImage:
    try:
        with warnings.catch_warnings():
            # Pillow paralajmëron për foto shumë të mëdha; ne e trajtojmë si gabim.
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=ALLOWED_FORMATS) as source:
                if source.width * source.height > MAX_PIXELS:
                    raise DomainError("Foto ka rezolucion shumë të madh.")
                source.load()
                image = ImageOps.exif_transpose(source)  # rrotullimi i saktë
    except (UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise DomainError("Foto është e dëmtuar ose nuk lexohet.") from None
    except OSError:  # skedar i cunguar etj.
        raise DomainError("Foto është e dëmtuar ose nuk lexohet.") from None

    icc_profile = image.info.get("icc_profile")  # ngjyrat e sakta (s'ka të dhëna personale)
    image = _normalize_mode(image)
    full = _resized(image, FULL_SIZE)
    return ProcessedImage(
        full=_encode(full, icc_profile),
        thumb=_encode(_resized(image, THUMB_SIZE), icc_profile),
        width=full.width,
        height=full.height,
    )


async def process_image_async(data: bytes) -> ProcessedImage:
    return await asyncio.to_thread(process_image, data)


def _normalize_mode(image: Image.Image) -> Image.Image:
    """WebP pranon RGB/RGBA; paleta, CMYK, gri etj. konvertohen."""
    if image.mode in ("RGB", "RGBA"):
        return image
    has_alpha = image.mode in ("LA", "PA") or "transparency" in image.info
    return image.convert("RGBA" if has_alpha else "RGB")


def _resized(image: Image.Image, max_side: int) -> Image.Image:
    copy = image.copy()
    copy.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)  # vetëm zvogëlon
    return copy


def _encode(image: Image.Image, icc_profile: bytes | None) -> bytes:
    out = io.BytesIO()
    # Pa parametrin `exif`: metadata nuk kopjohen në skedarin e ri.
    image.save(out, format="WEBP", quality=WEBP_QUALITY, method=4, icc_profile=icc_profile)
    return out.getvalue()
