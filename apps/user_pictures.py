"""The picture a person gives for a profile or an organisation.

A picture is served to everyone, by its file name, straight from disk. So what
is stored is never the file that was sent: :func:`profile_picture` reads the
file as a picture, draws it anew in a small size and gives it a name of ours.
Only PNG, JPEG, WebP and GIF are read. The notes a camera writes into a file
(place, time, device) are not in the new one.
"""

from __future__ import annotations

import io
import logging
import uuid
import warnings

from django.core.files.base import ContentFile
from django.utils.translation import gettext_lazy

logger = logging.getLogger(__name__)

__all__ = [
    "MAX_BYTES",
    "MAX_PIXELS",
    "SIDE",
    "NotAPicture",
    "PictureTooLarge",
    "profile_picture",
    "why_not",
]

#: Formats that are read; the decoder follows the content, never the name.
FORMATS = ("PNG", "JPEG", "WEBP", "GIF")
MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 40_000_000
#: Longest side of the stored picture.
SIDE = 512

TOO_LARGE = gettext_lazy("This picture is too large. Choose one of up to 10 MB.")
NOT_A_PICTURE = gettext_lazy(
    "This file is not a picture we can show. Choose a PNG, JPEG, WebP or GIF file."
)


class NotAPicture(ValueError):
    """The file cannot be used. The text is for the log."""


class PictureTooLarge(NotAPicture):
    """More bytes or more pixels than we draw."""


def why_not(refused: NotAPicture) -> str:
    """What to tell the person who sent the file; the reason goes to the log."""
    logger.info("A picture was refused: %r, from %r", refused, refused.__cause__)
    if isinstance(refused, PictureTooLarge):
        return str(TOO_LARGE)
    return str(NOT_A_PICTURE)


def profile_picture(upload) -> ContentFile:
    """*upload* drawn anew as PNG or JPEG of at most ``SIDE`` pixels a side."""
    from PIL import Image, ImageOps

    data = upload.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise PictureTooLarge("more bytes than MAX_BYTES")
    try:
        with warnings.catch_warnings():
            # Pillow only warns about a picture that unpacks to a huge one.
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=FORMATS) as opened:
                if opened.width * opened.height > MAX_PIXELS:
                    raise PictureTooLarge("more pixels than MAX_PIXELS")
                opened.draft("RGB", (SIDE * 2, SIDE * 2))
                picture = ImageOps.exif_transpose(opened)
                clear = "A" in picture.getbands() or "transparency" in picture.info
                picture = picture.convert("RGBA" if clear else "RGB")
    except NotAPicture:
        raise
    except Exception as exc:  # noqa: BLE001 - a decoder may raise anything
        raise NotAPicture("the decoder refused it") from exc

    picture.thumbnail((SIDE, SIDE))
    # A new picture has none of the notes of the old one.
    fresh = Image.new(picture.mode, picture.size)
    fresh.paste(picture)
    out = io.BytesIO()
    if clear:
        fresh.save(out, "PNG", optimize=True)
    else:
        fresh.save(out, "JPEG", quality=88)
    ending = "png" if clear else "jpg"
    return ContentFile(out.getvalue(), name=f"{uuid.uuid4().hex}.{ending}")
