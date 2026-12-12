#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The production image ships every tool scitex-writer's compile requires.

WHY THIS TEST EXISTS. Measured 2026-12-04 on prod (release 4): the editor
compile rendered a manuscript's claims and then stopped at writer's dependency
check, "Missing required tools". The prod image lacked ``texcount`` (and
``csv2latex``, needed whenever a manuscript has table sources), so no editor
compile on scitex.ai could produce a PDF, claims or not. Dev's image had them,
so nothing flagged it before prod.

``Dockerfile.prod`` now installs them, and its build-time smoke test runs each
required tool INSIDE the built image, so a missing tool fails the build rather
than every compile. These assertions keep that smoke test in step with the
installed writer's OWN dependency check (``check_dependancy_commands.sh``): if
writer starts requiring a new tool, this fails until the image covers it.

THE LIMIT. This reads files; it does not build the image. The smoke test in
``Dockerfile.prod`` is what executes the tools inside the image.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO / "deployment" / "docker" / "docker_prod" / "Dockerfile.prod"

#: ``! command -v X`` checks in writer's script that are NOT compile tools:
#: npm guards an optional frontend step; timeout/apt/yum/sudo are helpers.
_NOT_COMPILE_TOOLS = frozenset({"npm", "timeout", "apt", "yum", "sudo", "python3"})


def _writer_check_script() -> Path:
    scitex_writer = pytest.importorskip("scitex_writer")
    root = Path(scitex_writer.__file__).resolve().parent
    return root / "scripts" / "shell" / "modules" / "check_dependancy_commands.sh"


def _writer_required_tools() -> set[str]:
    text = _writer_check_script().read_text(encoding="utf-8")
    found = set(re.findall(r"!\s*command -v\s+([A-Za-z0-9_.+-]+)", text))
    return found - _NOT_COMPILE_TOOLS


def _smoke_test_block() -> str:
    text = DOCKERFILE.read_text(encoding="utf-8")
    start = text.index("# Smoke test (fail the build early")
    return text[start:]


def test_writer_check_script_is_found():
    # Arrange
    script = _writer_check_script()
    # Act
    exists = script.is_file()
    # Assert
    assert exists, f"scitex-writer dependency check not found at {script}"


def test_writer_requires_texcount():
    # Arrange
    tools = _writer_required_tools()
    # Act
    required = "texcount" in tools
    # Assert
    assert required, (
        f"writer's required tools no longer include texcount: {sorted(tools)}"
    )


def test_smoke_test_runs_every_writer_required_tool():
    # Arrange
    smoke = _smoke_test_block()
    tools = _writer_required_tools()
    # Act
    missing = sorted(
        t for t in tools if not re.search(rf"(?<![\w-]){re.escape(t)}(?![\w-])", smoke)
    )
    # Assert
    assert missing == [], (
        f"Dockerfile.prod smoke test does not check writer-required tools: {missing}"
    )


def test_smoke_test_executes_the_optional_xelatex_compiler():
    # Arrange
    smoke = _smoke_test_block()
    # Act
    check = re.search(r"^\s+xelatex --version\s+&&", smoke, re.MULTILINE)
    # Assert
    assert check is not None


@pytest.mark.parametrize("package", ["texlive-extra-utils", "csv2latex", "texlive-xetex"])
def test_image_installs_the_writer_tool_package(package):
    # Arrange
    text = DOCKERFILE.read_text(encoding="utf-8")
    # Act
    installed = (
        re.search(rf"^\s*{re.escape(package)}\s*\\\s*$", text, flags=re.MULTILINE)
        is not None
    )
    # Assert
    assert installed, f"Dockerfile.prod does not apt-install {package}"
