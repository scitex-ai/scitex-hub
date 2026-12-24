"""The inquiry forms take what people send and not what programs send."""

import re

import pytest
from django.urls import reverse

from apps.infra.public_app.models import ServiceInquiry
from apps.infra.public_app.services.inquiry_screening import (
    MAX_SECONDS,
    OPENED_FIELD,
    TRAP_FIELD,
)

from ._inquiry_forms import opened

pytestmark = pytest.mark.django_db

PAGES = ["public_app:contact", "public_app:services"]
TYPED = {"name": "Hanako", "request": "Could you help us with our data?"}

AUTOMATED = {
    "the trap is filled in": {**opened(), TRAP_FIELD: "https://example.com"},
    "sent at once": opened(0),
    "the page was never opened": {},
    "the note is made up": {OPENED_FIELD: "inquiry:1abcde:xyz"},
    "the note is old": opened(MAX_SECONDS + 60),
}


@pytest.mark.parametrize("page", PAGES)
def test_what_a_person_sends_is_taken(client, page):
    # Arrange
    form = {**TYPED, **opened()}
    # Act
    client.post(reverse(page), form)
    # Assert
    assert ServiceInquiry.objects.count() == 1


@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("extra", AUTOMATED.values(), ids=AUTOMATED.keys())
def test_what_a_program_sends_is_not_taken(client, page, extra):
    # Arrange
    form = {**TYPED, **extra}
    # Act
    client.post(reverse(page), form)
    # Assert
    assert ServiceInquiry.objects.count() == 0


@pytest.mark.parametrize("page", PAGES)
def test_a_refused_text_stays_in_the_form_and_the_page_says_so(client, page):
    # Arrange
    form = {**TYPED, **opened(0)}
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
