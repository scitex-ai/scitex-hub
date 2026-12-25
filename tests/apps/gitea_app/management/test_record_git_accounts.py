"""The people who were there before the record: whose account is surely theirs."""

import io
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.utils import timezone

from apps.infra.gitea_app.models import GitAccount
from apps.infra.gitea_app.services.own_account import NotOwnAccount, login_of
from tests._git_server import GitServer

pytestmark = pytest.mark.django_db


@pytest.fixture
def server(settings):
    with GitServer() as running:
        settings.GITEA_URL = running.url
        settings.GITEA_TOKEN = "t"  # pragma: allowlist secret
        yield running


def _said(*words):
    out = io.StringIO()
    call_command("record_git_accounts", *words, stdout=out)
    return out.getvalue()


def _recorded():
    return sorted(GitAccount.objects.values_list("user__username", flat=True))


@pytest.fixture
def people(server):
    """Two clear cases, one with another address by now, and two that are not clear."""
    names = ("clear", "moved", "older", "chief", "without")
    # bulk_create: rows from before, no account is made or recorded for them now
    rows = [User(username=n, email=f"{n}@example.org") for n in names]
    found = {user.username: user for user in User.objects.bulk_create(rows)}
    now = timezone.now()
    server.account("Clear", "clear@example.org", created=now.isoformat())
    minutes_before = (now - timedelta(minutes=20)).isoformat()
    server.account("moved", "elsewhere@example.org", created=minutes_before)
    server.account("older", "older@example.org")
    server.account("chief", "chief@example.org", admin=True, created=now.isoformat())
    server.account("held-name")
    return found


def test_accounts_made_with_the_person_are_recorded(server, people):
    # Arrange
    # Act
    _said("--apply")
    # Assert
    assert _recorded() == ["clear", "moved"]


def test_the_others_are_listed_with_the_reason(server, people):
    # Arrange
    # Act
    said = _said("--apply")
    # Assert
    assert [
        f"user {people['older'].pk}, account {server.accounts['older']['id']}: it is older"
        in said,
        f"user {people['chief'].pk}, account {server.accounts['chief']['id']}: an admin"
        in said,
        "recorded 2, not recorded 2, recorded before 0" in said,
    ] == [True, True, True]


def test_another_address_is_noted(server, people):
    # Arrange
    # Act
    said = _said()
    # Assert
    assert said.count("different addresses") == 1


def test_without_apply_nothing_is_written(server, people):
    # Arrange
    # Act
    said = _said()
    # Assert
    assert (_recorded(), "would record 2" in said) == ([], True)


def test_a_second_run_finds_nothing_new(server, people):
    # Arrange
    _said("--apply")
    # Act
    said = _said("--apply")
    # Assert
    assert "recorded 0, not recorded 2, recorded before 2" in said


def test_somebody_can_confirm_an_administrator_by_hand(server, people):
    # Arrange
    pair = f"{people['chief'].pk}={server.accounts['chief']['id']}"
    # Act
    _said("--apply", "--person", pair)
    # Assert
    assert login_of(people["chief"]) == "chief"


def test_an_administrator_nobody_confirmed_is_nobodys(server, people):
    # Arrange
    GitAccount.objects.create(
        user=people["chief"], account_id=server.accounts["chief"]["id"]
    )
    # Act
    # Assert
    with pytest.raises(NotOwnAccount):
        login_of(people["chief"])


@pytest.mark.parametrize("pair", ["1", "1=999999", "one=two"])
def test_a_pair_that_does_not_exist_stops_everything(server, people, pair):
    # Arrange
    # Act
    # Assert
    with pytest.raises(CommandError):
        _said("--apply", "--person", pair)


def test_it_names_nobody(server, people):
    # Arrange
    # Act
    said = _said()
    # Assert
    assert not any(name in said for name in ("clear", "moved", "chief", "held-name"))


def test_a_server_without_accounts_is_not_an_answer(server, people):
    # Arrange
    server.accounts.clear()
    # Act
    # Assert
    with pytest.raises(CommandError):
        _said("--apply")


# EOF
