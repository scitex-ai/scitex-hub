"""New requests on the keeper's page are announced once, and the keeper is spared."""

from __future__ import annotations

import time

import pytest
from django.core.cache import cache

from apps.infra.push_app.models import PushAnnouncement
from apps.infra.push_app.services import keeper as service

pytestmark = pytest.mark.django_db
FIRST, SECOND = "g-20261223000000-abcdef01", "g-20261223000100-abcdef02"


@pytest.fixture
def ask(django_capture_on_commit_callbacks):
    def ask():
        with django_capture_on_commit_callbacks(execute=True):
            return service.announce_waiting_requests()

    return ask


def test_the_administrator_is_told_that_a_request_waits(
    ask, keeper, administrator, add_device, push_service, phone
):
    # Arrange
    add_device(administrator)
    keeper.holds(FIRST)
    # Act
    ask()
    # Assert
    assert phone.read(push_service.received[0][2]) == {
        "title": "SciTeX",
        "body": "A request is waiting for your approval.",
        "url": "/security/keeper/review/",
        "tag": "keeper",
    }


def test_the_keeper_gets_the_question_of_the_approval_page(
    ask, keeper, administrator, add_device
):
    # Arrange
    add_device(administrator)
    # Act
    ask()
    # Assert
    assert [r["op"] for r in keeper.received] == ["review.pending"]


def test_each_request_is_announced_once(
    ask, keeper, administrator, add_device, push_service
):
    # Arrange
    add_device(administrator)
    keeper.holds(FIRST)
    ask()
    keeper.holds(FIRST, SECOND)
    # Act
    ask()
    # Assert
    assert len(push_service.received) == 2


def test_a_restart_does_not_repeat_an_announcement(
    ask, keeper, administrator, add_device, push_service
):
    # Arrange
    add_device(administrator)
    keeper.holds(FIRST)
    ask()
    cache.clear()
    # Act
    ask()
    # Assert
    assert len(push_service.received) == 1


def test_only_administrators_are_told(
    ask, keeper, administrator, person, add_device, push_service
):
    # Arrange
    add_device(administrator, "/administrator")
    add_device(person, "/person")
    keeper.holds(FIRST)
    # Act
    ask()
    # Assert
    assert [r[0] for r in push_service.received] == ["/administrator"]


def test_the_keeper_is_not_asked_without_the_setting(
    ask, keeper, administrator, add_device, push_site
):
    # Arrange
    add_device(administrator)
    push_site.KEEPER_NOTIFY_ENABLED = False
    # Act
    result = ask()
    # Assert
    assert (result, keeper.received) == ("off", [])


def test_the_keeper_is_not_asked_when_none_is_configured(
    ask, keeper, administrator, add_device, push_site
):
    # Arrange
    add_device(administrator)
    push_site.SCITEX_SECURITY_KEEPER_REVIEW_SOCKET = None
    # Act
    result = ask()
    # Assert
    assert result == "off"


def test_the_keeper_is_not_asked_while_no_administrator_has_a_device(
    ask, keeper, administrator, person, add_device
):
    # Arrange
    add_device(person)
    # Act
    result = ask()
    # Assert
    assert (result, keeper.received) == ("no device", [])


def test_the_lock_is_held_while_the_keeper_is_asked_and_free_after(
    ask, keeper, administrator, add_device
):
    # Arrange
    add_device(administrator)
    # Act
    ask()
    # Assert
    assert (keeper.locked_while_asked, cache.get(service.LOCK)) == ([True], None)


def test_a_second_poller_does_not_ask(ask, keeper, administrator, add_device):
    # Arrange
    add_device(administrator)
    cache.add(service.LOCK, "another worker", timeout=60)
    # Act
    result = ask()
    # Assert
    assert (result, keeper.received) == ("already asking", [])


def test_a_second_poller_leaves_the_lock_of_the_first(
    ask, keeper, administrator, add_device
):
    # Arrange
    add_device(administrator)
    cache.add(service.LOCK, "another worker", timeout=60)
    # Act
    ask()
    # Assert
    assert cache.get(service.LOCK) == "another worker"


def test_after_a_failure_the_next_question_waits(
    ask, keeper, administrator, add_device
):
    # Arrange
    add_device(administrator)
    keeper.answer = None
    # Act
    results = [ask(), ask(), ask()]
    # Assert
    assert (results, len(keeper.received)) == (
        ["no answer", "waiting after a failure", "waiting after a failure"],
        1,
    )


def test_an_outage_is_one_line_in_the_log(
    ask, keeper, administrator, add_device, caplog
):
    # Arrange
    add_device(administrator)
    keeper.answer = None
    # Act
    with caplog.at_level("WARNING", logger="scitex"):
        for _again in range(3):
            ask()
            cache.delete(service.WAIT)
    # Assert
    assert caplog.text.count("keeper notifications: no answer") == 1


def test_a_keeper_that_is_back_is_asked_as_before(
    ask, keeper, administrator, add_device, push_service
):
    # Arrange
    add_device(administrator)
    keeper.answer = None
    ask()
    cache.delete(service.WAIT)
    keeper.holds(FIRST)
    # Act
    result = ask()
    # Assert
    assert (result, cache.get(service.FAILURES)) == ("announced 1", None)


@pytest.mark.parametrize(
    "answer",
    [
        {"ok": False, "error": "no"},
        {"ok": True},
        {"ok": True, "grants": [{"id": "not-an-id"}]},
        {"ok": True, "grants": ["x"]},
    ],
)
def test_an_answer_that_is_no_list_of_requests_announces_nothing(
    ask, keeper, administrator, add_device, answer
):
    # Arrange
    add_device(administrator)
    keeper.answer = answer
    # Act
    result = ask()
    # Assert
    assert (result, PushAnnouncement.objects.count()) == ("no answer", 0)


def test_a_keeper_that_stays_silent_does_not_hold_the_worker(push_site):
    # Arrange
    push_site.KEEPER_NOTIFY_RELAY = ["sleep", "30"]
    started = time.monotonic()
    # Act
    try:
        waited = service.waiting_request_ids(timeout=0.3)
    except service.KeeperSilent:
        waited = time.monotonic() - started
    # Assert
    assert waited < 5
