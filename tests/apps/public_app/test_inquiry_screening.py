"""The inquiry forms take what people send and not what programs send."""

import re

import pytest
from django.urls import reverse

from apps.infra.public_app.models import ServiceInquiry
from apps.infra.public_app.services.inquiry_screening import (
    HELD_BACK,
    MAX_SECONDS,
    OPENED_FIELD,
    TRAP_FIELD,
)

from ._inquiry_forms import opened

pytestmark = pytest.mark.django_db

PAGES = ["public_app:contact", "public_app:services"]
TYPED = {"name": "Hanako", "request": "Could you help us with our data?"}

#: Opened "in an hour": less than the minimum ago, however slow the test machine is.
AT_ONCE = opened(-3600)

AUTOMATED = {
    "the trap is filled in": {**opened(), TRAP_FIELD: "https://example.com"},
    "sent at once": AT_ONCE,
    "the page was never opened": {},
    "the note is made up": {OPENED_FIELD: "inquiry:1abcde:xyz"},
    "the note is old": opened(MAX_SECONDS + 60),
}


def _held(inquiry):
    return inquiry.notify_error.startswith(HELD_BACK)


@pytest.mark.parametrize("page", PAGES)
def test_what_a_person_sends_is_not_held_back(client, page):
    # Arrange
    form = {**TYPED, **opened()}
    # Act
    client.post(reverse(page), form)
    # Assert
    assert _held(ServiceInquiry.objects.get()) is False


@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("extra", AUTOMATED.values(), ids=AUTOMATED.keys())
def test_what_a_program_sends_is_kept_and_marked(client, page, extra):
    # Arrange
    form = {**TYPED, **extra}
    # Act
    client.post(reverse(page), form)
    # Assert
    assert _held(ServiceInquiry.objects.get()) is True


def test_nobody_is_told_about_a_held_back_inquiry(
    client, settings, django_capture_on_commit_callbacks
):
    # Arrange
    form = {**TYPED, **AT_ONCE}
    # Act
    with django_capture_on_commit_callbacks() as waiting:
        client.post(reverse("public_app:contact"), form)
    # Assert
    assert waiting == []


@pytest.mark.parametrize("page", PAGES)
def test_a_refused_text_stays_in_the_form_and_the_page_says_so(client, page):
    # Arrange
    form = {**TYPED, **AT_ONCE}
    # Act
    shown = client.post(reverse(page), form).content.decode()
    # Assert
    assert (TYPED["request"] in shown, "Please press Send once more" in shown) == (
        True,
        True,
    )


@pytest.mark.parametrize("page", PAGES)
def test_the_page_carries_both_fields_and_nobody_can_reach_the_trap(client, page):
    # Arrange
    shown = client.get(reverse(page)).content.decode()
    # Act
    trap = re.search(rf'<div hidden[^>]*>\s*<label>.*?name="{TRAP_FIELD}"[^>]*>', shown)
    # Assert
    assert (bool(trap), 'tabindex="-1"' in trap[0], f'name="{OPENED_FIELD}"' in shown) == (
        True,
        True,
        True,
    )
