#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/deployment/test_tex_runs_for_the_compile_containers.py

"""In the production image TeX runs for the user of the compile containers.

``writer_slot_1`` and ``_2`` start the engine as user and group 2000; every other
service of the same image runs as ``scitex``. The step that sets this up checks
itself while the image is built. Here: it is there, it comes after every step that
runs TeX as ``scitex``, and its number is the one scitex-writer uses.
"""

import re
from pathlib import Path

import pytest

DOCKERFILE = (
    Path(__file__).resolve().parents[2]
    / "deployment/docker/docker_prod/Dockerfile.prod"
)
STEP = "groupadd --gid 2000 compile"


@pytest.fixture(scope="module")
def runtime():
    """The runtime stage: the image that is shipped."""
    return DOCKERFILE.read_text(encoding="utf-8").split(" AS runtime\n", 1)[1]


@pytest.fixture(scope="module")
def step(runtime):
    """The step itself, without the lines around it."""
    start = runtime.index(STEP)
    return runtime[runtime.rindex("\nRUN ", 0, start) : runtime.index("\n\n", start)]


def test_the_step_is_there_once(runtime):
    # Arrange
    # Act
    found = runtime.count(STEP)
    # Assert
    assert found == 1


def test_no_step_runs_tex_as_the_service_user_afterwards(runtime, step):
    # Arrange
    after = runtime.split(step, 1)[1]
    # Act
    used = re.findall(r"\b(?:pdflatex|xelatex|lualatex|latexmk)\b", after)
    # Assert
    assert used == []


def test_the_step_runs_as_root(runtime, step):
    # Arrange
    before = runtime.split(step, 1)[0]
    # Act
    user = re.findall(r"^USER (\S+)", before, re.MULTILINE)[-1]
    # Assert
    assert user == "root"


@pytest.mark.parametrize("tool", ["synctex", "kpse"])
def test_tools_the_editor_uses_stay_open(step, tool):
    # Arrange
    left_out = re.search(r"grep -vE '([^']+)'", step)[1]
    # Act
    named = tool in left_out
    # Assert
    assert named


def test_the_number_is_the_one_of_the_compile_containers():
    # Arrange
    worker = pytest.importorskip("scitex_writer._compile._slot_worker")
    # Act
    number = worker.ENGINE_ID
    # Assert
    assert number == 2000


# EOF
