"""Pictures uploaded for the first slide of a deck, where they are the slide's background.

A picture is prepared once, when it is uploaded: turned upright (phone photos), put on the
slides' dark blue where it is transparent, cropped around its centre to the slide's 16:9
proportions, reduced to at most 2560 x 1440 pixels and saved as JPEG. The form shows the
prepared picture, so what the admin sees is what the slide gets.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_WIDTH, MAX_HEIGHT = 2560, 1440
# Larger pictures are refused before being decoded (a small file can hold a huge picture).
MAX_PIXELS = 60_000_000
MIN_SIDE = 16
JPEG_QUALITY = 88


class CoverImageError(Exception):
    """The file is not a picture that can be read."""


@dataclass(frozen=True)
class PreparedImage:
    data: bytes
    width: int
    height: int


def _hex_color(value: str) -> tuple[int, int, int]:
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _cropped(image: Image.Image, ratio: float) -> Image.Image:
    width, height = image.size
    if width / height > ratio:
        new_width = round(height * ratio)
        left = (width - new_width) // 2
        return image.crop((left, 0, left + new_width, height))
    new_height = round(width / ratio)
    top = (height - new_height) // 2
    return image.crop((0, top, width, top + new_height))


def prepare_cover_image(data: bytes, background: str, ratio: float = 16 / 9) -> PreparedImage:
    """The picture as stored for a slide background. `background` (hex RGB) fills transparent parts."""
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as opened:
            if opened.width * opened.height > MAX_PIXELS:
                raise CoverImageError
            image = ImageOps.exif_transpose(opened)
            image.load()
            if image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info):
                rgba = image.convert("RGBA")
                flat = Image.new("RGB", rgba.size, _hex_color(background))
                flat.paste(rgba, mask=rgba.getchannel("A"))
                image = flat
            else:
                image = image.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as error:
        raise CoverImageError from error

    image = _cropped(image, ratio)
    if min(image.size) < MIN_SIDE:
        raise CoverImageError
    if image.width > MAX_WIDTH:
        image = image.resize((MAX_WIDTH, round(MAX_WIDTH / ratio)), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=JPEG_QUALITY, optimize=True)
    return PreparedImage(buffer.getvalue(), image.width, image.height)
