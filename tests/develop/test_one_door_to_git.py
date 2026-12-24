"""The Hub runs Git in a project's folder through ``services.project_git`` only.

There Git gets the settings of the Hub, only the project's own repository, and an
address on our server that the Hub itself knows. A direct call has none of that,
and nobody would notice: it answers the same. So a new one is refused here.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FOLDERS = ("apps", "config")
DOOR = "apps/infra/project_app/services/project_git/"
#: Calls that are not in a project's folder. Each says where it runs instead.
ELSEWHERE = {
    "apps/infra/project_app/git_source_safety.py": "a clone into a new folder",
    "apps/infra/project_app/services/writer_template_mirror.py": "the Hub's own copy",
    "apps/infra/public_app/views/status/package_versions.py": "the Hub's own checkout",
}
STARTERS = {
    "run",
    "Popen",
    "call",
    "check_call",
    "check_output",
    "getoutput",
    "getstatusoutput",
    "system",
    "popen",
    "create_subprocess_exec",
    "create_subprocess_shell",
    "execv",
    "execvp",
    "posix_spawn",
}
LIBRARIES = {"git", "dulwich", "pygit2"}


def _first_word(node) -> str:
    """The program an expression starts, as far as the text tells it."""
    while isinstance(node, ast.BinOp):
        node = node.left
    if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
        return _first_word(node.elts[0])
    if isinstance(node, ast.JoinedStr) and node.values:
        return _first_word(node.values[0])
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        words = node.value.split()
        return Path(words[0]).name if words else ""
    return ""


def direct_calls(source: str) -> list[int]:
    """The lines on which *source* starts Git past the door."""
    tree = ast.parse(source)
    found = []
    # A name that holds such a list counts like the list itself.
    named = {
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and _first_word(node.value) == "git"
        for target in node.targets
        if isinstance(target, ast.Name)
    }

    def is_git(node) -> bool:
        while isinstance(node, ast.BinOp):
            node = node.left
        if isinstance(node, ast.List) and node.elts:
            first = node.elts[0]
            if isinstance(first, ast.Starred):
                return is_git(first.value)
        if isinstance(node, ast.Name):
            return node.id in named
        return _first_word(node) == "git"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(alias.name.split(".")[0] in LIBRARIES for alias in node.names):
                found.append(node.lineno)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            if (node.module or "").split(".")[0] in LIBRARIES:
                found.append(node.lineno)
        elif isinstance(node, ast.Return):  # for somebody else to start
            if isinstance(node.value, (ast.List, ast.Name)) and is_git(node.value):
                found.append(node.lineno)
        elif isinstance(node, ast.Call):
            called = ast.unparse(node.func)
            owner, _, name = called.rpartition(".")
            if name not in STARTERS or owner == "project_git":
                continue
            given = [*node.args, *(k.value for k in node.keywords if k.arg == "args")]
            if any(is_git(argument) for argument in given[:2]):
                found.append(node.lineno)
    return sorted(found)


def _sources():
    for folder in FOLDERS:
        for path in sorted((ROOT / folder).rglob("*.py")):
            name = path.relative_to(ROOT).as_posix()
            if "node_modules" in path.parts or "tests" in path.parts:
                continue
            if not name.startswith(DOOR):
                yield name, path


@pytest.mark.guards(defect="the Hub starts git in a project past services.project_git")
def test_no_module_starts_git_past_the_door():
    # Arrange
    allowed = set(ELSEWHERE)
    # Act
    found = {
        name: lines
        for name, path in _sources()
        if (lines := direct_calls(path.read_text(encoding="utf-8")))
    }
    # Assert
    new = {name: lines for name, lines in found.items() if name not in allowed}
    assert new == {}, "use apps.infra.project_app.services.project_git.run"


def test_every_exception_is_still_needed():
    # Arrange
    names = sorted(ELSEWHERE)
    # Act
    unused = [n for n in names if not direct_calls((ROOT / n).read_text("utf-8"))]
    # Assert
    assert unused == []


@pytest.mark.parametrize(
    "line",
    [
        'subprocess.run(["git", "status"])',
        'subprocess.run(["git"] + args, cwd=x)',
        'subprocess.Popen(["/usr/bin/git", "log"])',
        'subprocess.check_output("git status", shell=True)',
        'os.system("git status")',
        'command = ["git", "log"]\nsubprocess.run(command)',
        'command = ["git", "log"]\nsubprocess.run([*command, "-n1"])',
        'command = ["git", "log"]\nsubprocess.run(args=command)',
        'def f():\n    return ["git", "log"]',
        "import git",
        "from git import Repo",
        "from dulwich import porcelain",
    ],
)
def test_the_check_sees_a_direct_call(line):
    # Arrange
    # Act
    found = direct_calls(line)
    # Assert
    assert len(found) == 1


@pytest.mark.parametrize(
    "line",
    [
        'project_git.run(["git", "status"], cwd=x)',
        'subprocess.run(["pdflatex", "git"])',
        'choices = [("git", "Cloned from Git URL")]',
    ],
)
def test_the_check_leaves_other_lines_alone(line):
    # Arrange
    # Act
    found = direct_calls(line)
    # Assert
    assert found == []


@pytest.mark.parametrize(
    "image", ["docker_dev/Dockerfile", "docker_prod/Dockerfile.prod"]
)
def test_an_image_takes_no_look_alike_for_a_repository(image):
    # Arrange
    text = (ROOT / "deployment/docker" / image).read_text(encoding="utf-8")
    # Act
    found = text.count("git config --system safe.bareRepository explicit")
    # Assert
    assert found == 1


# EOF
