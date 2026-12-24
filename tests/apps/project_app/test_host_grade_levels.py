"""A host names the levels of its material grades itself (SCITEX_HUB_GRADE_LEVELS).

One host with four levels of its own, through every part of the Hub that knows
grades; the Hub without the setting beside it; and a real start with a good and
with a bad definition.
"""

import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.utils import translation
from scitex_sdk import grades as shared
from scitex_sdk.app.api_ops import operations

from apps.infra import hub_api
from apps.infra.llm_app.assistant import destinations
from apps.infra.llm_app.assistant.actions import ActionContext
from apps.infra.llm_app.assistant.app_prompt import AppPromptRequest
from apps.infra.llm_app.assistant.grade_gate import Regrade
from apps.infra.llm_app.assistant.history_clearance import allowed_history
from apps.infra.project_app.models import Project
from apps.infra.project_app.services import grades
from apps.infra.project_app.templatetags.grade_tags import page_levels

REPO = Path(__file__).resolve().parents[3]

FOUR = json.dumps(
    [
        {"id": "open", "level": 1, "names": {"en": "Open", "ja": "公開"}},
        {"id": "staff", "level": 3, "names": {"en": "Staff only", "ja": "職員まで"}},
        {"id": "board", "level": 5, "names": {"en": "Board only", "ja": "役員まで"}},
        {"id": "secret", "level": 8, "names": {"en": "Secret", "ja": "極秘"}},
    ]
)


@pytest.fixture
def four_levels():
    # The Hub's own addresses are built once per process, with the levels in force
    # then: first loaded below, they would keep these four for every later test.
    import config.urls  # noqa: F401

    grades.apply_host_levels(FOUR)
    yield
    shared.use_levels()


def _grade_field():
    """``hub.files.grade`` as the Hub declares it now: summary, help, values."""
    (op,) = [
        op for op in operations(hub_api.PLUGIN) if op.operation_id == "hub.files.grade"
    ]
    return op.summary, op.params[0].description, op.params[0].enum


# -- without the setting ----------------------------------------------------


def test_without_the_setting_the_api_offers_the_three_grades():
    # Arrange
    expected = (
        "Set a file's or folder's material grade (which AI may receive it): "
        "public < internal < confidential; "
        "file_id is the path with ~ for / (data~raw.csv)",
        "public, internal or confidential",
        ("public", "internal", "confidential"),
    )
    # Act
    declared = _grade_field()
    # Assert
    assert declared == expected


def test_without_the_setting_the_page_states_the_three_grades():
    # Arrange
    expected = [("public", 1, "public"), ("internal", 4, "internal")]
    expected += [("confidential", 8, "confidential")]
    # Act
    with translation.override("en"):
        page = page_levels()
    # Assert
    assert [tuple(row.values()) for row in page["levels"]] == expected


def test_without_the_setting_a_refusal_keeps_its_words():
    # Arrange
    refusal = Regrade("a.txt", "internal", "public", kind="grade")
    # Act
    text = refusal.message("en")
    # Assert
    assert "may not lower 'a.txt' from internal to public" in text


# -- a host with four -------------------------------------------------------


def test_the_api_names_the_hosts_levels(four_levels):
    # Arrange
    summary = (
        "Set a file's or folder's material grade (which AI may receive it): "
        "open < staff < board < secret; "
        "file_id is the path with ~ for / (data~raw.csv)"
    )
    # Act
    declared = _grade_field()
    # Assert
    assert declared == (
        summary,
        "open (Open), staff (Staff only), board (Board only) or secret (Secret)",
        ("open", "staff", "board", "secret"),
    )


def test_a_page_states_the_hosts_names_in_the_users_language(four_levels):
    # Arrange
    with translation.override("ja"):
        # Act
        page = page_levels()
    # Assert
    assert ([row["name"] for row in page["levels"]], page["unmarked"]) == (
        ["公開", "職員まで", "役員まで", "極秘"],
        "staff",
    )


@pytest.mark.django_db
def test_a_real_page_carries_the_levels_once(four_levels):
    # Arrange
    client = Client()
    client.force_login(User.objects.create_user("lv-page"))
    # Act
    html = client.get("/apps/").content.decode()
    # Assert
    assert (html.count('id="stx-grade-levels"'), html.count('"id": "board"')) == (1, 1)


@pytest.fixture
def lab(tmp_path, four_levels):
    """An owner's project, on a Hub whose API was mounted with the four levels."""
    import config.urls
    from config.urls_v1 import v1_urlpatterns

    owner = User.objects.create_user("lv-owner")
    Project.objects.create(name="lab", slug="lab", owner=owner)
    root = tmp_path / "data" / "users" / "lv-owner" / "proj" / "lab"
    root.mkdir(parents=True)
    (root / "plan.md").write_text("a plan")
    urls = types.ModuleType("four_levels_urls")
    urls.urlpatterns = v1_urlpatterns() + config.urls.urlpatterns
    client = Client()
    client.force_login(owner)
    with override_settings(BASE_DIR=tmp_path, ROOT_URLCONF=urls):
        yield client, root


def _set_grade(client, grade):
    return client.post(
        "/api/v1/hub/files/plan.md/grade",
        json.dumps({"project": "lv-owner/lab", "grade": grade}),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=f"lv-{grade}",
    )


@pytest.mark.django_db
@pytest.mark.parametrize("grade", ["open", "staff", "board", "secret"])
def test_the_api_takes_each_of_the_hosts_levels(lab, grade):
    # Arrange
    client, _root = lab
    # Act
    response = _set_grade(client, grade)
    # Assert
    assert (response.status_code, response.json()["data"]["grade"]) == (200, grade)


@pytest.mark.django_db
def test_the_api_refuses_a_level_the_host_does_not_have(lab):
    # Arrange
    client, _root = lab
    # Act
    response = _set_grade(client, "confidential")
    # Assert
    assert (
        response.status_code,
        "open, staff, board, secret" in response.json()["detail"],
    ) == (400, True)


@pytest.mark.django_db
@pytest.mark.parametrize("clearance, given", [("staff", False), ("board", True)])
def test_an_ai_gets_a_file_up_to_its_own_level(lab, clearance, given):
    # Arrange
    client, root = lab
    _set_grade(client, "board")
    # Act
    refused = grades.check(root, "plan.md", clearance, "Ours")
    # Assert
    assert (refused is None) is given


def test_a_destination_is_cleared_for_one_of_the_hosts_levels(four_levels):
    # Arrange
    entry = {"provider": "P", "api_base": "http://127.0.0.1:9/v1"}
    named = [("a", {"clearance": "board"}), ("b", {}), ("c", {"clearance": "public"})]
    extras = [{**entry, "label": n, "model": n, **more} for n, more in named]
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=json.dumps(extras)):
        listed = [(e.label, e.clearance) for e in destinations.catalog()]
    # Assert: one that names none gets the lowest, an unknown level leaves it out.
    assert [row for row in listed if row[0] in "abc"] == [("a", "board"), ("b", "open")]


@pytest.mark.parametrize(
    "step, level",
    [(1, "open"), (2, "open"), (3, "staff"), ("4", "staff"), ("5", "board"), (7, "board"), (8, "secret")],
)
def test_a_threshold_may_be_a_step_and_is_kept_as_an_id(four_levels, step, level):
    # Arrange
    entry = {"provider": "P", "model": "m", "api_base": "http://127.0.0.1:9/v1"}
    extras = json.dumps([{**entry, "label": "stepped", "clearance": step}])
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=extras):
        shown = [e.as_dict() for e in destinations.catalog() if e.label == "stepped"]
    # Assert
    assert [row["clearance"] for row in shown] == [level]


@pytest.mark.parametrize("value", [0, 9, -1, 4.5, 4.0, True, "0", "9", "4.5", "05", " 5", "\uff15", "x", [5]])
def test_what_is_no_step_and_no_level_leaves_the_destination_out(four_levels, value):
    # Arrange
    entry = {"provider": "P", "model": "m", "api_base": "http://127.0.0.1:9/v1"}
    extras = json.dumps([{**entry, "label": "wrong", "clearance": value}])
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=extras):
        labels = [e.label for e in destinations.catalog()]
    # Assert
    assert "wrong" not in labels


@pytest.mark.parametrize(
    "value, level", [("5", "board"), ("board", "board"), ("9", "open"), ("", "open")]
)
def test_the_default_destinations_threshold_comes_as_text(four_levels, value, level):
    # Arrange
    setting = override_settings(SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE=value)
    # Act
    with setting:
        clearance = destinations._default_clearance()
    # Assert
    assert clearance == level


def test_a_host_without_a_level_at_step_one_does_not_start():
    # Arrange: an AI with the threshold 1 would have no level to be held to.
    definition = json.loads(FOUR)[1:]
    # Act
    refused = pytest.raises(grades.LevelsError, match="step 1")
    # Assert
    with refused:
        grades.apply_host_levels(definition)


def test_what_forgets_to_say_a_clearance_gets_the_lowest_of_the_host(four_levels):
    # Arrange
    turn = ActionContext(request=None, user=None)
    # Act
    prompt = AppPromptRequest(
        user=None, path="", project_root=None, language=None, can_act=False
    )
    # Assert
    assert (turn.clearance, prompt.clearance) == ("open", "open")


class _Address:
    """Stands for a destination's address: it knows its own id."""

    def __init__(self, own):
        self.own = own

    def matches(self, destination_id):
        return destination_id == self.own


def _ai(own, clearance):
    return destinations.AssistantDestination(
        label=own, destination=_Address(own), clearance=clearance
    )


@pytest.mark.parametrize(
    "then, now, kept",
    [
        ("staff", "board", 1),
        ("board", "staff", 0),
        ("internal", "board", 0),  # from before the host named its own levels
        ("internal", "secret", 1),
    ],
)
def test_old_messages_go_by_the_hosts_levels(four_levels, then, now, kept):
    # Arrange
    writer, reader = _ai("writer", "open"), _ai("reader", now)
    said = [{"role": "user", "destination_id": "writer", "clearance": then}]
    # Act
    allowed, _withheld = allowed_history(said, reader, [writer, reader])
    # Assert
    assert len(allowed) == kept


def test_the_pane_refuses_to_lower_a_grade_by_the_hosts_names(four_levels):
    # Arrange
    refusal = Regrade("plan.md", "board", "staff", kind="grade")
    # Act
    text = refusal.message("ja")
    # Assert
    assert "「役員まで」から「職員まで」" in text


# -- a real start -----------------------------------------------------------

SHOW = (
    "from apps.infra.project_app.services import grades;"
    "print('LEVELS', *grades.ids(), grades.unmarked())"
)
#: How each kind of process comes up.
STARTS = {
    "web": ["-c", "import config.asgi;" + SHOW],
    "celery": [
        "-c",
        "from config import celery_app; celery_app.loader.import_default_modules();" + SHOW,
    ],
    "command": ["manage.py", "shell", "-c", SHOW],
}


def _start(kind, **setting):
    env = {k: v for k, v in os.environ.items() if "HUB_GRADE_" not in k}
    return subprocess.run(
        [sys.executable, *STARTS[kind]],
        env={**env, **setting},
        cwd=REPO,
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize("kind", STARTS)
def test_every_kind_of_process_starts_with_the_hosts_levels(kind):
    # Arrange
    setting = {"SCITEX_HUB_GRADE_LEVELS": FOUR, "SCITEX_HUB_GRADE_UNMARKED": "board"}
    # Act
    done = _start(kind, **setting)
    # Assert
    assert "LEVELS open staff board secret board" in done.stdout, done.stderr[-2000:]


@pytest.mark.parametrize(
    "setting, said",
    [
        (
            {"SCITEX_HUB_GRADE_LEVELS": FOUR.replace('"level": 5', '"level": 3')},
            "level 3 (board): 3 does not come after 3",
        ),
        (
            {"SCITEX_HUB_GRADE_LEVELS": FOUR, "SCITEX_HUB_GRADE_UNMARKED": "open"},
            "unmarked material cannot be 'open'",
        ),
        ({"SCITEX_HUB_GRADE_LEVELS": "[{"}, "SCITEX_HUB_GRADE_LEVELS is not JSON"),
    ],
)
def test_a_bad_definition_stops_the_start(setting, said):
    # Arrange
    kind = "command"
    # Act
    done = _start(kind, **setting)
    # Assert
    assert (done.returncode != 0, said in done.stderr) == (True, True)


@pytest.mark.parametrize("name", ["staff-only", "3", "1_2"])
def test_an_id_the_api_or_a_threshold_cannot_carry_is_refused(name):
    # Arrange
    definition = FOUR.replace('"staff"', f'"{name}"')
    # Act
    refused = pytest.raises(grades.LevelsError, match=name)
    # Assert
    with refused:
        grades.apply_host_levels(definition)
