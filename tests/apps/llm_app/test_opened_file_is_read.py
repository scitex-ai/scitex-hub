"""The AI that opens a small text file gets its text, if its clearance allows it."""

from types import SimpleNamespace

import pytest

from apps.infra.llm_app.assistant.actions import ActionResult
from apps.infra.llm_app.assistant.file_contents import MAX_BYTES, with_contents
from apps.infra.llm_app.assistant.step_records import step_detail
from apps.infra.project_app.services import grades

TABLE = "month,count\n4月,12\n5月,18\n"


def _opened(root, path, clearance=None):
    """What the model gets for ``hub.files.get`` of *path*."""
    ctx = SimpleNamespace(clearance=clearance or grades.highest(), destination="An AI")
    facts = {"path": path, "kind": "file", "download_url": "/signed/files/abc"}
    result = ActionResult({"ok": True, "status": 200, "data": facts})
    return with_contents(result, root.resolve(), ctx).data["data"]


@pytest.fixture
def table(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data/monthly.csv").write_text(TABLE, encoding="utf-8")
    return tmp_path


def test_a_small_table_comes_as_text(table):
    # Arrange
    path = "data/monthly.csv"
    # Act
    facts = _opened(table, path)
    # Assert
    assert facts["content"] == TABLE


def test_the_model_gets_no_signed_address(table):
    # Arrange
    path = "data/monthly.csv"
    # Act
    facts = _opened(table, path)
    # Assert
    assert "signed" not in str(facts)


def test_a_file_graded_higher_is_not_read(table):
    # Arrange
    grades.set_grade(table, "data/monthly.csv", grades.highest())
    # Act
    facts = _opened(table, "data/monthly.csv", clearance=grades.lowest())
    # Assert
    assert ("content" in facts, bool(facts["content_note"])) == (False, True)


def test_the_text_the_api_gives_any_key_does_not_pass_the_clearance(table):
    # Arrange
    grades.set_grade(table, "data/monthly.csv", grades.highest())
    ctx = SimpleNamespace(clearance=grades.lowest(), destination="An AI")
    facts = {
        "path": "data/monthly.csv",
        "content": TABLE,
        "download_url": "https://example.org/signed/files/abc",
    }
    result = ActionResult({"ok": True, "status": 200, "data": facts})
    # Act
    got = with_contents(result, table.resolve(), ctx).data["data"]
    # Assert
    assert "content" not in got


def test_a_link_to_a_file_graded_higher_is_not_read(table):
    # Arrange
    grades.set_grade(table, "data/monthly.csv", grades.highest())
    (table / "easy.csv").symlink_to(table / "data/monthly.csv")
    # Act
    facts = _opened(table, "easy.csv", clearance=grades.lowest())
    # Assert
    assert "content" not in facts


@pytest.mark.parametrize("path", ["../outside.csv", "/etc/hostname", "missing.csv"])
def test_nothing_outside_the_project_is_read(table, path):
    # Arrange
    (table.parent / "outside.csv").write_text("secret")
    # Act
    facts = _opened(table, path)
    # Assert
    assert "content" not in facts


def test_a_link_out_of_the_project_is_not_read(table):
    # Arrange
    (table.parent / "outside.csv").write_text("secret")
    (table / "way.csv").symlink_to(table.parent / "outside.csv")
    # Act
    facts = _opened(table, "way.csv")
    # Assert
    assert "content" not in facts


@pytest.mark.parametrize(
    "data, said",
    [(b"a" * (MAX_BYTES + 1), "bytes"), (b"\x89PNG\x00\xff", "not a text file")],
    ids=["long", "picture"],
)
def test_what_is_not_given_is_said(table, data, said):
    # Arrange
    (table / "other").write_bytes(data)
    # Act
    facts = _opened(table, "other")
    # Assert
    assert said in facts["content_note"]


def test_a_refusal_of_the_operation_stays_as_it_is(table):
    # Arrange
    refusal = ActionResult({"ok": False, "status": 404, "error": "not found"})
    # Act
    result = with_contents(refusal, table, SimpleNamespace())
    # Assert
    assert result is refusal


def test_the_text_is_not_kept_in_the_step_log():
    # Arrange
    action = SimpleNamespace(operation="hub.files.get", name="hub_files_get")
    result = ActionResult({"ok": True, "data": {"content": TABLE}})
    # Act
    kept = step_detail(action, result, "ok")
    # Assert
    assert kept == ""
