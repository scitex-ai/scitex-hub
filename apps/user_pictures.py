"""The picture a person gives for a profile or an organisation.

A picture is served to everyone, by its file name, straight from disk. So what
is stored is never the file that was sent: :func:`profile_picture` reads the
file as a picture, draws it anew in a small size and gives it a name of ours.
Only PNG, JPEG, WebP and GIF are read. The notes a camera writes into a file
(place, time, device) are not in the new one.
"""

from __future__ import annotations

import io
import uuid
import warnings

from django.core.files.base import ContentFile
from django.utils.translation import gettext_lazy

__all__ = ["MAX_BYTES", "MAX_PIXELS", "SIDE", "NotAPicture", "profile_picture"]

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
    """The file cannot be used; the text is for the person who sent it."""


def profile_picture(upload) -> ContentFile:
    """*upload* drawn anew as PNG or JPEG of at most ``SIDE`` pixels a side."""
    from PIL import Image, ImageOps

    data = upload.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise NotAPicture(TOO_LARGE)
    try:
        with warnings.catch_warnings():
            # Pillow only warns about a picture that unpacks to a huge one.
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=FORMATS) as opened:
                if opened.width * opened.height > MAX_PIXELS:
                    raise NotAPicture(TOO_LARGE)
                opened.draft("RGB", (SIDE * 2, SIDE * 2))
                picture = ImageOps.exif_transpose(opened)
                clear = "A" in picture.getbands() or "transparency" in picture.info
                picture = picture.convert("RGBA" if clear else "RGB")
    except NotAPicture:
        raise
    except Exception as exc:  # noqa: BLE001 - a decoder may raise anything
        raise NotAPicture(NOT_A_PICTURE) from exc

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
