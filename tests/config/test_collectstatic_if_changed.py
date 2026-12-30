"""collectstatic is skipped only when its last output still stands.

The real command and the real production storage backend, on a small tree.
"""

import json
import os
from io import StringIO

import pytest
from django.conf import settings
from django.core.management import call_command
from django.test import override_settings

from config.settings.settings_static import hashed_storages


@pytest.fixture
def tree(tmp_path):
    """``(sources, output)`` with one stylesheet that names one picture."""
    sources, output = tmp_path / "static", tmp_path / "out"
    sources.mkdir()
    (sources / "a.css").write_text("body { background: url(b.svg); }")
    (sources / "b.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    with override_settings(
        STATIC_ROOT=str(output),
        STATICFILES_DIRS=[str(sources)],
        STATICFILES_FINDERS=["django.contrib.staticfiles.finders.FileSystemFinder"],
        STORAGES=hashed_storages(settings.STORAGES),
    ):
        yield sources, output


def _run() -> bool:
    """Whether the last output was kept."""
    said = StringIO()
    call_command("collectstatic_if_changed", stdout=said, verbosity=0)
    return "kept" in said.getvalue()


def _made(output, name):
    return output / json.loads((output / "staticfiles.json").read_text())["paths"][name]


def test_the_first_run_makes_the_files(tree):
    # Arrange
    _sources, output = tree
    # Act
    kept = _run()
    # Assert
    assert (kept, _made(output, "a.css").is_file()) == (False, True)


def test_a_second_run_keeps_them(tree):
    # Arrange
    _run()
    # Act
    kept = _run()
    # Assert
    assert kept is True


def test_a_changed_source_is_processed(tree):
    # Arrange
    sources, output = tree
    _run()
    before = _made(output, "a.css")
    (sources / "a.css").write_text("body { color: red; }")
    # Act
    _run()
    # Assert
    assert _made(output, "a.css") != before


def test_a_new_source_is_processed(tree):
    # Arrange
    sources, output = tree
    _run()
    (sources / "c.css").write_text("p { margin: 0; }")
    # Act
    _run()
    # Assert
    assert _made(output, "c.css").is_file()


@pytest.mark.parametrize("lost", ["made", "manifest", "record"])
def test_a_missing_part_of_the_output_is_made_again(tree, lost):
    # Arrange
    _sources, output = tree
    _run()
    made = _made(output, "a.css")
    paths = {
        "made": made,
        "manifest": output / "staticfiles.json",
        "record": output / ".collected.json",
    }
    os.remove(paths[lost])
    # Act
    kept = _run()
    # Assert
    assert (kept, made.is_file()) == (False, True)


def test_a_broken_reference_still_stops_the_start(tree):
    # Arrange
    sources, _output = tree
    _run()
    (sources / "a.css").write_text("body { background: url(gone.svg); }")
    # Act
    # Assert
    with pytest.raises(ValueError):
        _run()


def test_a_run_that_failed_is_not_kept_the_next_time(tree):
    # Arrange
    sources, _output = tree
    _run()
    (sources / "a.css").write_text("body { background: url(gone.svg); }")
    with pytest.raises(ValueError):
        _run()
    # Act
    # Assert
    with pytest.raises(ValueError):
        _run()
