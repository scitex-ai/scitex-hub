"""Many Linux accounts in one write (real files, in a folder of the test's own)."""

import shutil
import subprocess
from io import StringIO

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command

from apps.infra.accounts_app.services import unix_accounts, unix_user
from apps.infra.accounts_app.services.unix_accounts import Account, add_missing

FILES = ("passwd", "shadow", "group", "gshadow")


@pytest.fixture
def etc(tmp_path):
    """The files of a fresh Debian container, with one person already there."""
    folder = tmp_path / "etc"
    folder.mkdir()
    (folder / "passwd").write_text(
        "root:x:0:0:root:/root:/bin/bash\n"
        "carol:x:100007:100007:Carol:/old/home:/bin/zsh\n"
    )
    (folder / "shadow").write_text(
        "root:*:20000:0:99999:7:::\ncarol:$y$kept:20000::::::\n"
    )
    (folder / "group").write_text("root:x:0:\ncarol:x:100007:\n")
    (folder / "gshadow").write_text("root:*::\ncarol:!::\n")
    (folder / "shadow").chmod(0o640)
    (folder / "gshadow").chmod(0o640)
    return folder


def _people(count):
    return [Account(f"p{n}", 100_100 + n, f"/data/users/p{n}") for n in range(count)]


def _read(etc):
    return {name: (etc / name).read_text() for name in FILES}


def _line(etc, file, name):
    lines = (etc / file).read_text().splitlines()
    return [line for line in lines if line.startswith(f"{name}:")]


def test_the_lines_are_those_of_useradd(etc):
    # Arrange
    dave = Account("dave", 100_042, "/app/data/users/dave")
    # Act
    add_missing([dave], etc)
    # Assert
    assert (
        _line(etc, "passwd", "dave"),
        _line(etc, "group", "dave"),
        _line(etc, "gshadow", "dave"),
        _line(etc, "shadow", "dave")[0].split(":")[1:2],
    ) == (
        ["dave:x:100042:100042::/app/data/users/dave:/bin/bash"],
        ["dave:x:100042:"],
        ["dave:!::"],
        ["!"],
    )


def test_what_was_there_stays_letter_for_letter(etc):
    # Arrange
    before = _read(etc)
    carol = Account("carol", 100_007, "/data/users/carol")
    # Act
    add_missing([carol, *_people(3)], etc)
    # Assert
    after = _read(etc)
    assert all(after[name].startswith(before[name]) for name in FILES)


def test_owner_and_mode_of_the_files_stay(etc):
    # Arrange
    before = [(etc / name).stat().st_mode for name in FILES]
    # Act
    add_missing(_people(2), etc)
    # Assert
    assert [(etc / name).stat().st_mode for name in FILES] == before


def test_a_second_run_changes_nothing(etc):
    # Arrange
    add_missing(_people(5), etc)
    before = _read(etc)
    # Act
    outcome = add_missing(_people(5), etc)
    # Assert
    assert (_read(etc), len(outcome.present), outcome.created) == (before, 5, [])


def test_nothing_is_left_beside_the_files(etc):
    # Arrange
    # Act
    add_missing(_people(5), etc)
    # Assert
    assert sorted(path.name for path in etc.iterdir()) == sorted(FILES)


@pytest.mark.parametrize(
    ("account", "reason"),
    [
        (Account("a:b", 100_050, "/x"), "not a possible account name"),
        (Account("a\nroot2", 100_050, "/x"), "not a possible account name"),
        (Account("-rf", 100_050, "/x"), "not a possible account name"),
        (Account("", 100_050, "/x"), "not a possible account name"),
        (Account("eve", 100_050, "/x:0:0"), "not a possible home folder"),
        (Account("eve", 100_007, "/x"), "UID 100007 belongs to another account"),
    ],
)
def test_one_that_cannot_be_made_has_a_reason_and_stops_nobody_else(
    etc, account, reason
):
    # Arrange
    others = _people(2)
    # Act
    outcome = add_missing([account, *others], etc)
    # Assert
    assert (outcome.failed, outcome.created) == ({account.name: reason}, ["p0", "p1"])


def test_a_group_with_another_number_is_not_taken_over(etc):
    # Arrange
    with (etc / "group").open("a") as file:
        file.write("eve:x:5000:\n")
    # Act
    outcome = add_missing([Account("eve", 100_050, "/x")], etc)
    # Assert
    assert outcome.failed == {"eve": "a group eve exists with another GID"}


def test_files_that_cannot_be_written_are_an_error(etc):
    # Arrange
    (etc / "gshadow").unlink()
    # Act
    refusal = pytest.raises(OSError)
    # Assert
    with refusal:
        add_missing(_people(2), etc)


def test_after_an_error_nobody_is_there_by_half(etc):
    # Arrange
    before = (etc / "passwd").read_text()
    (etc / "gshadow").unlink()
    # Act
    try:
        add_missing(_people(2), etc)
    except OSError:
        pass
    # Assert
    assert (etc / "passwd").read_text() == before


@pytest.mark.skipif(not shutil.which("pwck"), reason="pwck is not installed here")
def test_the_system_finds_no_fault_in_the_files(etc):
    # Arrange
    add_missing(_people(150), etc)
    # Act
    done = subprocess.run(
        ["pwck", "-r", "-q", str(etc / "passwd"), str(etc / "shadow")],
        capture_output=True,
        text=True,
    )
    # Assert
    assert "invalid" not in done.stdout + done.stderr


def _sync(etc):
    out, err = StringIO(), StringIO()
    call_command("sync_unix_users", "--accounts-only", etc=etc, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


@pytest.mark.django_db
def test_the_command_makes_everybody_with_the_number_of_before(etc):
    # Arrange
    people = User.objects.bulk_create(User(username=f"sync-{n}") for n in range(20))
    # Act
    _sync(etc)
    # Assert
    numbers = unix_accounts._numbers(etc / "passwd")
    assert [numbers.get(p.username) for p in people] == [
        unix_user.get_unix_uid(p) for p in people
    ]


@pytest.mark.django_db
def test_the_command_says_why_somebody_has_no_account(etc):
    # Arrange
    User.objects.bulk_create([User(username="bad:name"), User(username="sync-good")])
    # Act
    _out, err = _sync(etc)
    # Assert
    assert ("bad:name" in err, "sync-good" in err, "name" in err.split("): ")[-1]) == (
        True,
        False,
        True,
    )


@pytest.mark.django_db
def test_files_nobody_may_write_do_not_stop_the_start(etc):
    # Arrange
    User.objects.bulk_create([User(username="sync-good")])
    (etc / "passwd").unlink()
    # Act
    _out, err = _sync(etc)
    # Assert
    assert "no account could be made" in err


# EOF
