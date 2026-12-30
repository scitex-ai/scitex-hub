"""What one app declares confidential holds for the operations of every other app.

``answers-demo`` declares that people's answers lie in ``data/surveys``; the
project has no grades file. The model then names a file there in an operation
of ``assistant-demo``, a different package (both real plugins, as installed).
"""

import importlib
import sys

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.test import override_settings

from apps.infra.project_app.models import Project
from apps.infra.project_app.services import grades
from tests.apps.llm_app import answers_test_api, assistant_test_api
from tests.apps.llm_app.test_assistant_material_grades import _turn

ANSWERS = "data/surveys/q17.csv"


@pytest.fixture
def answers_app(demo_app, tmp_path):
    """Install ``answers-demo`` beside ``assistant-demo``; the Hub reads places once."""
    site = tmp_path / "answers-site"
    dist = site / "scitex_answers_demo-0.1.dist-info"
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: scitex-answers-demo\nVersion: 0.1\n"
    )
    (dist / "entry_points.txt").write_text(
        "[scitex.apis]\nanswers-demo = tests.apps.llm_app.answers_test_api:PLUGIN\n"
    )
    sys.path.insert(0, str(site))
    importlib.invalidate_caches()
    grades.app_places.cache_clear()
    enabled = (*settings.SCITEX_API_ENABLED_OPERATIONS, "answers-demo.surveys.count")
    with override_settings(SCITEX_API_ENABLED_OPERATIONS=enabled):
        yield demo_app
    sys.path.remove(str(site))
    importlib.invalidate_caches()
    grades.app_places.cache_clear()


def _project(base, username):
    user = User.objects.create_user(username)
    Project.objects.create(name="survey", slug="survey", owner=user)
    root = base / "data" / "users" / username / "proj" / "survey"
    (root / "data" / "surveys").mkdir(parents=True)
    (root / ANSWERS).write_text("what somebody answered")
    return user, root


def test_each_declared_place_is_collected_once():
    # Arrange
    plugins = [answers_test_api.PLUGIN, assistant_test_api.PLUGIN, answers_test_api.PLUGIN]
    # Act
    places = grades.places_of(plugins)
    # Assert
    assert [(p.path, p.grade) for p in places] == [("data/surveys", "confidential")]


@pytest.mark.django_db(transaction=True)
def test_another_apps_operation_is_refused_the_answers(answers_app, default_destination):
    # Arrange: the default destination's clearance is internal, no grades file.
    project = _project(answers_app, "pl-refused")
    # Act
    reply = _turn(default_destination, "pl-refused", project, named=ANSWERS)
    # Assert
    assert (reply["ok"], reply["grade"]) == (False, "confidential")
