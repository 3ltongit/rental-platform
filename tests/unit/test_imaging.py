"""Përpunimi i fotove me Pillow: zvogëlimi, rrotullimi, heqja e EXIF."""

import io

import pytest
from PIL import Image

from rental.core.exceptions import DomainError
from rental.core.imaging import FULL_SIZE, THUMB_SIZE, process_image

GPS_TAG = 0x8825  # GPSInfo
ORIENTATION_TAG = 0x0112
MAKE_TAG = 0x010F  # prodhuesi i aparatit


def _jpeg(width: int, height: int, *, orientation: int | None = None, gps: bool = False) -> bytes:
    image = Image.new("RGB", (width, height), "red")
    exif = Image.Exif()
    exif[MAKE_TAG] = "Telefoni i Artës"
    if orientation:
        exif[ORIENTATION_TAG] = orientation
    if gps:
        exif[GPS_TAG] = {1: "N", 2: (41.0, 19.0, 50.0), 3: "E", 4: (19.0, 49.0, 10.0)}
    out = io.BytesIO()
    image.save(out, format="JPEG", exif=exif)
    return out.getvalue()


def _open(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


def test_output_is_webp() -> None:
    result = process_image(_jpeg(800, 600))
    assert (_open(result.full).format, _open(result.thumb).format) == ("WEBP", "WEBP")
    assert result.extension == "webp"


def test_exif_with_gps_is_removed() -> None:
    original = _jpeg(800, 600, gps=True)
    assert GPS_TAG in _open(original).getexif()  # kontroll: fotoja e testit ka GPS
    result = process_image(original)
    for data in (result.full, result.thumb):
        image = _open(data)
        assert len(image.getexif()) == 0
        assert "exif" not in image.info


def test_large_photo_is_resized_keeping_aspect_ratio() -> None:
    result = process_image(_jpeg(4000, 3000))
    assert (result.width, result.height) == (FULL_SIZE, 1440)
    assert _open(result.full).size == (FULL_SIZE, 1440)
    assert _open(result.thumb).size == (THUMB_SIZE, 360)


def test_small_photo_is_not_enlarged() -> None:
    result = process_image(_jpeg(300, 200))
    assert _open(result.full).size == (300, 200)
    assert _open(result.thumb).size == (300, 200)


def test_phone_rotation_is_applied_before_exif_is_removed() -> None:
    # Orientimi 6 = foto e bërë vertikalisht: pikselët janë 1600x1200, shfaqet 1200x1600.
    result = process_image(_jpeg(1600, 1200, orientation=6))
    assert (result.width, result.height) == (1200, 1600)


def test_png_transparency_is_kept() -> None:
    out = io.BytesIO()
    Image.new("RGBA", (100, 100), (0, 0, 0, 0)).save(out, format="PNG")
    full = _open(process_image(out.getvalue()).full)
    assert full.mode == "RGBA"
    assert full.getpixel((50, 50))[3] == 0  # type: ignore[index]


@pytest.mark.parametrize("mode", ["CMYK", "L", "P"])
def test_other_color_modes_are_converted(mode: str) -> None:
    out = io.BytesIO()
    Image.new(mode, (100, 100)).save(out, format="JPEG" if mode == "CMYK" else "PNG")
    assert _open(process_image(out.getvalue()).full).mode in ("RGB", "RGBA")


def test_corrupted_image_is_rejected() -> None:
    truncated = _jpeg(800, 600)[:200]
    with pytest.raises(DomainError, match="dëmtuar"):
        process_image(truncated)


def test_non_image_is_rejected() -> None:
    with pytest.raises(DomainError):
        process_image(b"<svg xmlns='http://www.w3.org/2000/svg'/>")


def test_gif_is_rejected_even_if_valid() -> None:
    out = io.BytesIO()
    Image.new("RGB", (10, 10)).save(out, format="GIF")
    with pytest.raises(DomainError):
        process_image(out.getvalue())


@pytest.mark.filterwarnings(
    "ignore::PIL.Image.DecompressionBombWarning"
)  # Pillow e njofton; ne e refuzojmë
def test_decompression_bomb_is_rejected() -> None:
    # PNG i vogël në disk, por me 10000 x 10000 = 100 milionë piksele.
    out = io.BytesIO()
    Image.new("1", (10_000, 10_000)).save(out, format="PNG", optimize=True)
    assert len(out.getvalue()) < 100_000
    with pytest.raises(DomainError):
        process_image(out.getvalue())


def test_huge_resolution_is_rejected_before_decoding() -> None:
    import io

    from PIL import Image

    from rental.core import imaging
    from rental.core.exceptions import DomainError

    out = io.BytesIO()
    Image.new("1", (8000, 8000)).save(out, format="PNG")  # 64 MP, skedar i vogël
    with pytest.raises(DomainError, match="rezolucion"):
        imaging.process_image(out.getvalue())
