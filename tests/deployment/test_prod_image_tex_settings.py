"""TeX in the production image works in its own folder."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

DOCKERFILE = Path(__file__).resolve().parents[2] / "deployment/docker/docker_prod/Dockerfile.prod"


def _settings():
    line = re.search(r"^ENV (openin_any=.*)$", DOCKERFILE.read_text(encoding="utf-8"), re.M)
    return dict(pair.split("=") for pair in line[1].split())


def test_the_image_sets_all_three():
    # Arrange
    expected = {"openin_any": "p", "openout_any": "p", "shell_escape": "f"}
    # Act
    settings = _settings()
    # Assert
    assert settings == expected


@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="no TeX on this machine")
@pytest.mark.parametrize(("where", "works"), [("inside", True), ("outside", False)])
def test_tex_reads_its_own_folder_only(tmp_path, where, works):
    # Arrange
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "text.txt").write_text("inside")
    (tmp_path / "text.txt").write_text("outside")
    name = "text.txt" if where == "inside" else str(tmp_path / "text.txt")
    (folder / "a.tex").write_text(
        "\\documentclass{article}\\begin{document}\\input{%s}\\end{document}" % name
    )
    # Act
    run = subprocess.run(
        ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "a.tex"],
        cwd=folder,
        env={**os.environ, **_settings()},
        capture_output=True,
        timeout=120,
    )
    # Assert
    assert (run.returncode == 0) is works
