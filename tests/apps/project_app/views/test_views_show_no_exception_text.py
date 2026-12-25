"""An answer of a view does not hold what an unexpected exception or git wrote.

``except Exception as e`` catches everything, so its text can hold a path of
the server. A page gets ``told(e)`` (or a sentence of its own), and git's
stderr goes through ``git_failed``. An exception that is caught by name may
have words for people, so those are left alone.
"""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
VIEWS = [
    "apps/infra/project_app/views",
    "apps/infra/project_app/api_views_module",
    "apps/infra/llm_app/views",
    "apps/infra/workspace_api/views",
    "apps/workspace/console_app/views",
    "apps/workspace/my_projects_app/views",
]
SHOWN = {"error", "message", "detail", "errors", "push_error"}
SAFE = {"told", "git_failed", "type"}


def _name(node) -> str:
    return getattr(node, "attr", getattr(node, "id", ""))


def _holds(node, caught: set[str]) -> bool:
    """Whether the text of a caught exception, or of git, is in the answer."""
    if isinstance(node, ast.Call) and _name(node.func) in SAFE:
        return False
    if isinstance(node, ast.Name) and (node.id in caught or "stderr" in node.id):
        return True
    if isinstance(node, ast.Attribute) and node.attr == "stderr":
        return True
    return any(_holds(child, caught) for child in ast.iter_child_nodes(node))


def _shown(node) -> list:
    if isinstance(node, ast.Dict):
        return [
            value
            for key, value in zip(node.keys, node.values)
            if isinstance(key, ast.Constant) and key.value in SHOWN
        ]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if _name(node.func.value) == "messages":
            return node.args[1:]
    return []


def leaks(source: str) -> list[int]:
    """The lines where an answer shows such a text."""
    found = set()

    def walk(node, caught):
        if isinstance(node, ast.ExceptHandler) and node.name:
            wide = node.type is None or _name(node.type) in (
                "Exception",
                "BaseException",
            )
            caught = caught | {node.name} if wide else caught - {node.name}
        found.update(v.lineno for v in _shown(node) if _holds(v, caught))
        for child in ast.iter_child_nodes(node):
            walk(child, caught)

    walk(ast.parse(source), set())
    return sorted(found)


@pytest.mark.parametrize("folder", VIEWS)
def test_no_view_shows_it(folder):
    # Arrange
    files = sorted((ROOT / folder).rglob("*.py"))
    # Act
    found = [
        f"{file.relative_to(ROOT)}:{line}"
        for file in files
        for line in leaks(file.read_text())
    ]
    # Assert
    assert (bool(files), found) == (True, []), "use told(e) or git_failed(...)"


@pytest.mark.parametrize(
    ("answer", "is_found"),
    [
        ('return JsonResponse({"error": str(e)})', True),
        ('return JsonResponse({"error": f"Failed: {e}"})', True),
        ('messages.error(request, _("No: %(error)s") % {"error": e})', True),
        ('return JsonResponse({"error": done.stderr.strip()})', True),
        ('return JsonResponse({"error": told(e)})', False),
        ('logger.error(f"Failed: {e}")', False),
    ],
)
def test_the_check_finds_what_it_should(answer, is_found):
    # Arrange
    source = f"try:\n    pass\nexcept Exception as e:\n    {answer}\n".replace(
        "return ", "x = "
    )
    # Act
    found = leaks(source)
    # Assert
    assert bool(found) is is_found


def test_an_exception_caught_by_name_may_speak():
    # Arrange
    source = 'try:\n    pass\nexcept Refused as e:\n    x = {"error": str(e)}\n'
    # Act
    found = leaks(source)
    # Assert
    assert found == []
