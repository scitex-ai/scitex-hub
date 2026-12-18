"""`pytest tests/` must be able to reach every test file under tests/.

pyproject's norecursedirs patterns match a directory's basename at ANY depth.
Until 2026-12-05 they listed "scripts" and "deployment" so that the
repo-root directories were skipped, and as a side effect tests/scripts/ and
tests/deployment/ were skipped too, in every run including the required
check. Root-only exclusions now live in the root conftest.py's
collect_ignore, which is anchored to the root.
"""

import fnmatch
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _ini():
    return tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["pytest"][
        "ini_options"
    ]


def test_no_test_file_sits_under_a_norecursedirs_directory():
    # Arrange
    patterns = _ini()["norecursedirs"]
    files = sorted((ROOT / "tests").rglob("test_*.py"))
    # Act
    pruned = [
        str(path.relative_to(ROOT))
        for path in files
        if "node_modules" not in path.parts
        and any(
            fnmatch.fnmatch(part, pattern)
            for part in path.relative_to(ROOT / "tests").parts[:-1]
            for pattern in patterns
        )
    ]
    # Assert
    assert pruned == []


def test_root_only_directories_are_ignored_relative_to_the_root():
    # Arrange
    namespace = {}
    exec((ROOT / "conftest.py").read_text(), namespace)
    # Act
    ignored = sorted(namespace["collect_ignore"])
    # Assert
    assert ignored == ["data", "deployment", "docs", "scripts", "static"]
