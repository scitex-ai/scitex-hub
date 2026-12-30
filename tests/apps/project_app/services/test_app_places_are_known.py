"""The confidential places of the apps are known, or nothing goes to an AI.

A small package, installed for the test as a real one is, declares that people's
answers lie in ``data/surveys``. Then something about it cannot be read. One
assertion per test (STX-TQ007).
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import os
import shutil
import subprocess
import sys
from importlib.metadata import entry_points
from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.infra.project_app.services import grades
from config.celery_known_places import know_the_places

PACKAGE = "notes-demo"
FILE = "data/surveys/q17.csv"


def _forget():
    grades.app_places.cache_clear()
    grades._next_look = 0.0
    importlib.invalidate_caches()


def _write(info: Path, target: str = "tests.apps.llm_app.answers_test_api:PLUGIN"):
    info.mkdir(parents=True, exist_ok=True)
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {PACKAGE}\nVersion: 0.1\n"
    )
    (info / "entry_points.txt").write_text(f"[scitex.apis]\n{PACKAGE} = {target}\n")


@pytest.fixture
def package(tmp_path, settings):
    """The package, installed and trusted by name; none of its operations is enabled."""
    site = tmp_path / "site"
    info = site / "notes_demo-0.1.dist-info"
    _write(info)
    settings.SCITEX_API_TRUSTED_DISTRIBUTIONS = (
        *settings.SCITEX_API_TRUSTED_DISTRIBUTIONS,
        PACKAGE,
    )
    settings.SCITEX_HUB_API_NAMED_DISTRIBUTIONS = (PACKAGE,)
    sys.path.insert(0, str(site))
    _forget()
    yield SimpleNamespace(site=site, info=info, root=tmp_path / "project")
    site.chmod(0o755)
    sys.path.remove(str(site))
    _forget()


def _folder_unreadable(package):
    package.site.chmod(0)


def _list_unreadable(package):
    (package.info / "entry_points.txt").chmod(0)


def _not_installed(package):
    shutil.rmtree(package.info)


def _half_installed(package):
    (package.info / "METADATA").unlink()


def _does_not_load(package):
    _write(package.info, "tests.apps.llm_app.there_is_no_such_module:PLUGIN")


FAULTS = [
    _folder_unreadable,
    _list_unreadable,
    _not_installed,
    _half_installed,
    _does_not_load,
]
needs_rights = pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
every_fault = pytest.mark.parametrize("fault", FAULTS)
pytestmark = needs_rights


@pytest.fixture
def broken(package):
    """The package with its folder unreadable."""
    _folder_unreadable(package)
    return package


# -- what is known ------------------------------------------------------------------


def test_a_place_counts_although_no_operation_of_its_app_is_enabled(package):
    # Arrange
    root = package.root
    # Act
    grade = grades.grade_of(root, FILE)
    # Assert
    assert grade == "confidential"


def test_an_unreadable_folder_looks_like_no_app_to_python(broken):
    # Arrange
    names = [e.name for e in entry_points(group="scitex.apis")]
    # Act
    seen = PACKAGE in names
    # Assert
    assert not seen


@every_fault
def test_a_fault_is_an_error_and_not_an_empty_list(package, fault):
    # Arrange
    fault(package)
    # Act
    refused = pytest.raises(grades.PlacesUnknown)
    # Assert
    with refused:
        grades.app_places()


# -- a deployment that names no package ------------------------------------------------

#: A process of its own, because the settings read the variable when they load.
START = """
import tempfile
from config.celery_known_places import know_the_places
know_the_places(looks=1, pause=0)
from django.conf import settings
from apps.infra.project_app.services import grades
root = tempfile.mkdtemp()
print("RESULT", settings.SCITEX_HUB_API_NAMED_DISTRIBUTIONS, grades.places_known(),
      grades.grade_of(root, "notes.txt") == grades.unmarked() != grades.highest())
"""


def _start(variable: str | None) -> str:
    """Start a background process with the variable absent or as given; what it printed."""
    name = "SCITEX_HUB_API_TRUSTED_DISTRIBUTIONS"
    env = {key: value for key, value in os.environ.items() if key != name}
    if variable is not None:
        env[name] = variable
    done = subprocess.run(
        [sys.executable, "-c", START],
        cwd=Path(__file__).resolve().parents[4],
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    lines = [line for line in done.stdout.splitlines() if line.startswith("RESULT")]
    return lines[0] if lines else (done.stdout + done.stderr)[-2000:]


def test_with_the_setting_absent_all_is_well():
    # Arrange
    variable = None
    # Act
    said = _start(variable)
    # Assert
    assert said == "RESULT () True True"


def test_with_the_setting_empty_all_is_well():
    # Arrange
    variable = ""
    # Act
    said = _start(variable)
    # Assert
    assert said == "RESULT () True True"


def test_a_named_package_that_is_not_there_keeps_it_from_starting():
    # Arrange
    variable = "a-package-nobody-installed"
    # Act
    said = _start(variable)
    # Assert
    assert "Not started: the confidential places of the apps are not known." in said


# -- what the rest of the Hub gets while they are unknown ---------------------------------


@every_fault
def test_every_material_counts_as_the_highest(package, fault):
    # Arrange
    fault(package)
    # Act
    grade = grades.grade_of(package.root, "notes.txt")
    # Assert
    assert grade == grades.highest()


def test_a_material_is_refused_to_an_ai(broken):
    # Arrange
    broken.root.mkdir()
    (broken.root / "notes.txt").write_text("x")
    # Act
    refused = grades.check(broken.root, "notes.txt", "internal", "An AI")
    # Assert
    assert refused.grade == grades.highest()


def test_no_project_is_public(broken):
    # Arrange
    (broken.root / ".scitex").mkdir(parents=True)
    (broken.root / grades.GRADES_FILE).write_text("grades: {'**': public}\n")
    # Act
    public = grades.all_public(broken.root)
    # Assert
    assert public is False


def test_no_grade_is_written(broken):
    # Arrange
    broken.root.mkdir()
    # Act
    refused = pytest.raises(grades.GradesFileError)
    # Assert
    with refused:
        grades.set_grade(broken.root, "notes.txt", "public")


def test_the_log_says_why(broken, caplog):
    # Arrange
    caplog.set_level(logging.ERROR)
    # Act
    grades.places_known()
    # Assert
    assert "/site cannot be read" in caplog.text


def test_it_is_looked_for_again_and_found(broken):
    # Arrange
    grades.places_known()
    broken.site.chmod(0o755)
    grades._next_look = 0.0
    # Act
    grade = grades.grade_of(broken.root, FILE)
    # Assert
    assert grade == "confidential"


# -- what is visible ------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("fault, said", [(None, "known"), (_folder_unreadable, "unknown")])
def test_the_health_page_says_whether_they_are_known(package, client, fault, said):
    # Arrange
    if fault:
        fault(package)
    # Act
    answer = client.get("/healthz/").json()
    # Assert
    assert answer["app_places"] == said


@pytest.mark.django_db
def test_the_health_page_tells_an_outsider_no_name_and_no_path(broken, client):
    # Arrange
    secrets = (PACKAGE, "notes_demo", str(broken.site), "scitex.apis")
    # Act
    text = client.get("/healthz/").content.decode()
    # Assert
    assert [word for word in secrets if word in text] == []


@pytest.mark.django_db
def test_the_health_page_recovers_without_a_restart(package, client):
    # Arrange: the app's own module lies in the folder that cannot be read, and
    # Python has looked for it there meanwhile.
    (package.site / "notes_demo_api.py").write_text(
        "from tests.apps.llm_app.answers_test_api import PLUGIN\n"
    )
    _write(package.info, "notes_demo_api:PLUGIN")
    package.site.chmod(0)
    importlib.invalidate_caches()
    importlib.util.find_spec("notes_demo_api")
    during = client.get("/healthz/").json()["app_places"]
    package.site.chmod(0o755)
    grades._next_look = 0.0  # ten seconds later
    # Act
    after = client.get("/healthz/").json()["app_places"]
    # Assert
    assert (during, after) == ("unknown", "known")


def test_a_background_process_does_not_start(broken):
    # Arrange
    looks = 2
    # Act
    ends = pytest.raises(SystemExit)
    # Assert
    with ends:
        know_the_places(looks=looks, pause=0)


def test_a_background_process_starts_when_they_are_known(package):
    # Arrange
    looks = 1
    # Act
    answer = know_the_places(looks=looks, pause=0)
    # Assert
    assert answer is None


# -- an AI changes nothing meanwhile ----------------------------------------------------


@pytest.mark.django_db
def test_an_ai_changes_no_file_while_nothing_can_be_compared(broken, settings):
    # Arrange
    from django.contrib.auth.models import User

    from apps.infra.llm_app.assistant.grade_gate import regrade_refusal
    from apps.infra.project_app.models import Project

    settings.BASE_DIR = broken.root
    owner = User.objects.create_user("places-owner")
    project = Project.objects.create(name="notes", slug="notes", owner=owner)
    (broken.root / "data/users/places-owner/proj/notes").mkdir(
        parents=True, exist_ok=True
    )
    ctx = SimpleNamespace(project=project)
    writes = SimpleNamespace(verb="create", package="notes")
    # Act
    refused = regrade_refusal(ctx, writes, {"path": "notes.txt"})
    # Assert
    assert refused.kind == "unknown"


# EOF
