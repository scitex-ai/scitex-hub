"""The SIF definition must not be able to touch the build host's files."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SIF_DIR = (
    Path(__file__).resolve().parents[4] / "deployment/host-setup/jupyter-helper/sif"
)
_spec = importlib.util.spec_from_file_location("deflint", SIF_DIR / "deflint.py")
deflint = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(deflint)

HEADER = "Bootstrap: docker\nFrom: library/python@sha256:" + "0" * 64 + "\n"


def test_the_shipped_definition_passes():
    # Arrange
    text = (SIF_DIR / "jupyter.def").read_text()
    # Act
    problems = deflint.lint(text)
    # Assert
    assert problems == []


@pytest.mark.parametrize(
    "post",
    [
        "rm -rf /tmp/*",  # the 2026-12-04 incident
        "rm -rf /root/.cache /tmp/*",
        "rm -f /var/tmp/x",
        "rm -rf $HOME/.cache",
        "rm -rf ~/.cache",
        "rm -rf build",
        "cd /opt && rm -rf ../tmp/x",
        "true && rm -rf /home/someone",
        "rm -rf /usr/local",  # the prefix itself, not something under it
    ],
)
def test_rm_outside_the_image_is_refused(post):
    # Arrange
    text = HEADER + "%post\n    " + post + "\n"
    # Act
    problems = deflint.lint(text)
    # Assert
    assert any("rm target outside the image" in p for p in problems)


@pytest.mark.parametrize(
    "post", ["rm -rf /opt/scitex/build", "rm -f /usr/local/lib/x.pyc"]
)
def test_rm_under_image_only_prefixes_is_allowed(post):
    # Arrange
    text = HEADER + "%post\n    " + post + "\n"
    # Act
    problems = deflint.lint(text)
    # Assert
    assert problems == []


def test_a_setup_section_is_refused():
    # Arrange
    text = HEADER + "%setup\n    touch ${APPTAINER_ROOTFS}/x\n"
    # Act
    problems = deflint.lint(text)
    # Assert
    assert any("%setup" in p for p in problems)


def test_a_modifying_find_without_xdev_is_refused():
    # Arrange
    text = HEADER + "%post\n    find / -perm -4000 -exec chmod u-s {} +\n"
    # Act
    problems = deflint.lint(text)
    # Assert
    assert any("-xdev" in p for p in problems)


def test_the_build_script_isolates_apptainer_tmp_and_cache():
    # Arrange
    script = (SIF_DIR / "build.sh").read_text()
    # Act
    # Assert
    assert 'APPTAINER_TMPDIR="$scratch/tmp"' in script and "deflint.py" in script
