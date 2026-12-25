#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pictures of people and organisations are read as pictures.

They are served to everyone by their file name, so the stored file is always
one the Hub drew itself (``apps/user_pictures.py``): the real views with real
uploads into a real folder. One assertion per test (STX-TQ007).
"""

from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from apps.infra.accounts_app.models import UserProfile
from apps.infra.organizations_app.models import Organization, OrganizationMembership
from apps.infra.project_app.models import Project
from apps.user_pictures import (
    MAX_BYTES,
    MAX_PIXELS,
    NOT_A_PICTURE,
    TOO_LARGE,
    NotAPicture,
    PictureTooLarge,
    profile_picture,
    why_not,
)

pytestmark = [pytest.mark.security, pytest.mark.django_db]

_REPO_ROOT = Path(__file__).resolve().parents[2]
UPLOAD = "/apps/my-projects/api/avatar-upload/"
PAGE = b"<!doctype html><title>x</title><script>1</script>"
DRAWING = b'<svg xmlns="http://www.w3.org/2000/svg"><script>1</script></svg>'
NOT_PICTURES = {
    "page.html": PAGE,
    "drawing.svg": DRAWING,
    "page.png": PAGE,
    "empty.png": b"",
    "cut.png": b"\x89PNG\r\n\x1a\n" + b"0" * 40,
}


def _picture(kind: str = "PNG", size=(1200, 800), mode: str = "RGB", **more) -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, "steelblue").save(out, kind, **more)
    return out.getvalue()


def _file(name: str, content: bytes) -> SimpleUploadedFile:
    return SimpleUploadedFile(name, content, content_type="image/png")


def _drawn(content: bytes, name: str = "me.png") -> Image.Image:
    return Image.open(profile_picture(_file(name, content)))


@pytest.fixture
def media(settings, tmp_path) -> Path:
    settings.MEDIA_ROOT = str(tmp_path)
    return tmp_path


@pytest.fixture
def person(client, media) -> User:
    user = User.objects.create_user("picture-person", password="x")  # noqa: S106
    client.force_login(user)
    return user


@pytest.fixture
def organisation(person) -> Organization:
    org = Organization.objects.create(name="Picture Lab", slug="picture-lab")
    OrganizationMembership.objects.create(user=person, organization=org, role="admin")
    return org


# -- the function ---------------------------------------------------------------


@pytest.mark.parametrize("name", NOT_PICTURES)
def test_a_file_that_is_no_picture_is_refused(name):
    # Arrange
    upload = _file(name, NOT_PICTURES[name])
    # Act
    refused = pytest.raises(NotAPicture)
    # Assert
    with refused:
        profile_picture(upload)


def test_a_file_that_is_too_large_is_refused():
    # Arrange
    upload = _file("me.png", _picture() + b"0" * MAX_BYTES)
    # Act
    refused = pytest.raises(PictureTooLarge)
    # Assert
    with refused:
        profile_picture(upload)


def test_a_picture_of_too_many_pixels_is_refused():
    # Arrange
    out = io.BytesIO()
    Image.new("1", (8000, MAX_PIXELS // 8000 + 1)).save(out, "PNG")
    upload = _file("me.png", out.getvalue())
    # Act
    refused = pytest.raises(PictureTooLarge)
    # Assert
    with refused:
        profile_picture(upload)


@pytest.mark.parametrize(
    "refused, sentence",
    [
        (NotAPicture("/srv/data/x.png"), NOT_A_PICTURE),
        (PictureTooLarge("/srv/data/x.png"), TOO_LARGE),
    ],
)
def test_the_person_is_told_a_sentence_and_not_the_reason(refused, sentence):
    # Arrange
    wanted = str(sentence)
    # Act
    said = why_not(refused)
    # Assert
    assert said == wanted


@pytest.mark.parametrize("kind", ["PNG", "JPEG", "WEBP", "GIF"])
def test_every_usual_format_is_read(kind):
    # Arrange
    content = _picture(kind)
    # Act
    drawn = _drawn(content)
    # Assert
    assert drawn.size == (512, 341)


def test_a_clear_background_stays_clear():
    # Arrange
    out = io.BytesIO()
    Image.new("RGBA", (40, 40), (0, 0, 0, 0)).save(out, "PNG")
    # Act
    drawn = _drawn(out.getvalue())
    # Assert
    assert drawn.getpixel((5, 5))[3] == 0


def test_what_follows_the_picture_is_not_stored():
    # Arrange
    content = _picture("GIF", size=(8, 8)) + PAGE
    # Act
    stored = profile_picture(_file("me.gif", content)).read()
    # Assert
    assert b"<script>" not in stored


def test_a_turned_photo_is_stored_upright():
    # Arrange
    notes = Image.Exif()
    notes[0x0112] = 6  # taken with the camera on its side
    content = _picture("JPEG", exif=notes)
    # Act
    drawn = _drawn(content)
    # Assert
    assert drawn.size == (341, 512)


def test_the_notes_of_the_camera_are_left_out():
    # Arrange
    notes = Image.Exif()
    notes[0x010F] = "A Camera"
    content = _picture("JPEG", exif=notes)
    # Act
    drawn = _drawn(content)
    # Assert
    assert not drawn.getexif()


# -- the three uploads ------------------------------------------------------------


def _stored(media: Path) -> list[str]:
    return [path.name for path in media.rglob("*") if path.is_file()]


@pytest.mark.parametrize("name", ["page.html", "drawing.svg", "page.png"])
def test_the_picture_button_stores_no_other_file(client, person, media, name):
    # Arrange
    upload = _file(name, NOT_PICTURES[name])
    # Act
    client.post(UPLOAD, {"avatar": upload})
    # Assert
    assert _stored(media) == []


def test_the_picture_button_says_what_to_choose(client, person):
    # Arrange
    upload = _file("page.html", PAGE)
    # Act
    answer = client.post(UPLOAD, {"avatar": upload})
    # Assert
    assert (answer.status_code, "PNG" in answer.json()["error"]) == (400, True)


def test_the_picture_button_stores_a_name_of_ours(client, person, media):
    # Arrange
    upload = _file("me.html", _picture())
    # Act
    client.post(UPLOAD, {"avatar": upload})
    # Assert
    assert re.fullmatch(r"[0-9a-f]{32}\.jpg", _stored(media)[0])


def test_the_profile_page_stores_no_other_file(client, person, media):
    # Arrange
    upload = _file("page.html", PAGE)
    # Act
    client.post("/accounts/settings/profile/", {"avatar": upload, "bio": "x"})
    # Assert
    assert _stored(media) == []


def test_the_profile_page_keeps_the_rest_of_the_form(client, person):
    # Arrange
    upload = _file("page.html", PAGE)
    # Act
    client.post("/accounts/settings/profile/", {"avatar": upload, "bio": "I sail."})
    # Assert
    assert UserProfile.objects.get(user=person).bio == "I sail."


def test_the_organisation_page_stores_no_other_file(client, organisation, media):
    # Arrange
    upload = _file("page.html", PAGE)
    # Act
    client.post("/picture-lab/settings/api/general/", {"avatar": upload})
    # Assert
    assert _stored(media) == []


def test_the_organisation_page_stores_a_picture(client, organisation, media):
    # Arrange
    upload = _file("logo.png", _picture())
    # Act
    client.post("/picture-lab/settings/api/general/", {"avatar": upload})
    # Assert
    assert len(_stored(media)) == 1


def test_no_other_code_stores_an_upload_as_a_picture():
    # Arrange
    direct = re.compile(r"\.\w+ = request\.FILES")
    # Act
    found = [
        str(path.relative_to(_REPO_ROOT))
        for path in (_REPO_ROOT / "apps").rglob("*.py")
        if "tests" not in path.parts and direct.search(path.read_text("utf-8"))
    ]
    # Assert
    assert found == []


# -- files an app keeps for a project ------------------------------------------------


def test_a_kept_page_is_downloaded_not_shown(client, person, tmp_path, settings):
    # Arrange
    settings.BASE_DIR = tmp_path
    settings.SCITEX_HUB_USER_DATA_ROOT = str(tmp_path / "data" / "users")
    project = Project(name="lab", slug="lab", owner=person)
    project._skip_gitea_init = True
    project.save()
    (tmp_path / "data/users/picture-person/proj/lab").mkdir(parents=True, exist_ok=True)
    url = reverse("platform_api:filevault_file", args=["notes", "out/page.html"])
    client.post(f"{url}?project=lab", PAGE, content_type="application/octet-stream")
    # Act
    answer = client.get(f"{url}?project=lab")
    # Assert
    assert answer["Content-Disposition"].startswith("attachment")


# EOF
