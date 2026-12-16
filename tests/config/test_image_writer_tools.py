#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Both Hub images ship every tool scitex-writer's compile requires, alike.

WHY THIS TEST EXISTS. Measured 2026-12-04 on prod (release 4): the editor
compile rendered a manuscript's claims and then stopped at writer's dependency
check, "Missing required tools". The prod image lacked ``texcount`` (and
``csv2latex``, needed whenever a manuscript has table sources). Prod was fixed;
then on 2026-12-13 the dev image failed the same check ("Missing required
tools: xlsx2csv, csv2latex") because its LaTeX list was a separate copy.

Both Dockerfiles now feed ONE APT list (``deployment/docker/writer-compile-tools.apt``)
to their main apt-get install, ``xlsx2csv`` is a declared Python dependency of
the Hub (``pyproject.toml``), and each image's build-time smoke test runs the
required tools INSIDE the built image, so a missing tool fails the build rather
than every compile. These assertions keep both smoke tests in step with each
other and with the installed writer's OWN dependency check
(``check_dependancy_commands.sh``): if writer starts requiring a new tool, this
fails until both images cover it.

THE LIMIT. This reads files; it does not build the images. The smoke tests in
the Dockerfiles are what execute the tools inside each image.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DOCKER = REPO / "deployment" / "docker"
SHARED_APT_LIST = DOCKER / "writer-compile-tools.apt"
LEAF_BASELINE = DOCKER / "leaf-system-deps.apt"
IMAGES = {
    "dev": DOCKER / "docker_dev" / "Dockerfile",
    "prod": DOCKER / "docker_prod" / "Dockerfile.prod",
}
#: How both Dockerfiles expand the shared list inside their apt-get install.
SHARED_APT_EXPANSION = (
    "$(sed -e 's/#.*//' /opt/scitex-image-contract/writer-compile-tools.apt)"
)

#: ``! command -v X`` checks in writer's script that are NOT compile tools:
#: npm guards an optional frontend step; timeout/apt/yum/sudo are helpers.
_NOT_COMPILE_TOOLS = frozenset({"npm", "timeout", "apt", "yum", "sudo", "python3"})

#: Compilers a manuscript may opt into; writer checks them per compile, not in
#: the dependency script, so both images must still run them.
_OPTIONAL_COMPILERS = frozenset({"xelatex"})


def _writer_check_script() -> Path:
    scitex_writer = pytest.importorskip("scitex_writer")
    root = Path(scitex_writer.__file__).resolve().parent
    return root / "scripts" / "shell" / "modules" / "check_dependancy_commands.sh"


def _writer_required_tools() -> set[str]:
    text = _writer_check_script().read_text(encoding="utf-8")
    found = set(re.findall(r"!\s*command -v\s+([A-Za-z0-9_.+-]+)", text))
    return found - _NOT_COMPILE_TOOLS


def _smoke_test_block(image: str) -> str:
    text = IMAGES[image].read_text(encoding="utf-8")
    start = text.index("# Smoke test (fail the build early")
    return text[start:]


def _mentions(tool: str, text: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(tool)}(?![\w-])", text) is not None


def _apt_packages(path: Path = SHARED_APT_LIST) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [
        line.split("#", 1)[0].strip() for line in lines if line.split("#", 1)[0].strip()
    ]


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


@pytest.mark.parametrize("image", sorted(IMAGES))
def test_smoke_test_runs_every_writer_required_tool(image):
    # Arrange
    smoke = _smoke_test_block(image)
    tools = _writer_required_tools()
    # Act
    missing = sorted(t for t in tools if not _mentions(t, smoke))
    # Assert
    assert missing == [], (
        f"{IMAGES[image].name} smoke test does not check writer-required tools: {missing}"
    )


@pytest.mark.parametrize("image", sorted(IMAGES))
def test_smoke_test_executes_the_optional_xelatex_compiler(image):
    # Arrange
    smoke = _smoke_test_block(image)
    # Act
    check = re.search(r"^\s+xelatex --version\s+&&", smoke, re.MULTILINE)
    # Assert
    assert check is not None


def test_dev_and_prod_smoke_tests_check_the_same_writer_tools():
    # Arrange
    tools = _writer_required_tools() | _OPTIONAL_COMPILERS
    # Act
    checked = {
        image: sorted(t for t in tools if _mentions(t, _smoke_test_block(image)))
        for image in IMAGES
    }
    # Assert
    assert checked["dev"] == checked["prod"], checked


@pytest.mark.parametrize("image", sorted(IMAGES))
def test_image_installs_the_shared_apt_list(image):
    # Arrange
    text = IMAGES[image].read_text(encoding="utf-8")
    copy = re.search(
        r"^COPY\b.*deployment/docker/writer-compile-tools\.apt\s+"
        r"/opt/scitex-image-contract/writer-compile-tools\.apt\s*$",
        text,
        flags=re.MULTILINE,
    )
    # Act
    expansion_at = text.find(SHARED_APT_EXPANSION)
    install_at = text.find("apt-get install", copy.end() if copy else 0)
    # Assert
    assert (
        copy is not None,
        text.count(SHARED_APT_EXPANSION),
        install_at < expansion_at,
    ) == (
        True,
        1,
        True,
    ), f"{IMAGES[image].name} does not feed {SHARED_APT_LIST.name} to apt-get install"


@pytest.mark.parametrize("image", sorted(IMAGES))
def test_image_does_not_also_list_a_shared_package_inline(image):
    # Arrange
    text = IMAGES[image].read_text(encoding="utf-8")
    # Act
    inline = sorted(
        package
        for package in _apt_packages()
        if re.search(rf"^\s*{re.escape(package)}\s*\\\s*$", text, flags=re.MULTILINE)
    )
    # Assert
    assert inline == [], (
        f"{IMAGES[image].name} lists shared packages inline (edit "
        f"{SHARED_APT_LIST.name} instead): {inline}"
    )


@pytest.mark.parametrize(
    "package",
    ["texlive-extra-utils", "csv2latex", "texlive-xetex", "latexdiff", "parallel"],
)
def test_shared_apt_list_has_the_writer_tool_package(package):
    # Arrange
    packages = _apt_packages()
    # Act
    listed = package in packages
    # Assert
    assert listed, f"{SHARED_APT_LIST.name} does not list {package}"


#: Japanese manuscripts, per engine: pdfLaTeX needs CJKutf8 and the Wadalab
#: fonts; XeLaTeX needs the Noto CJK JP fonts Writer's article layouts name,
#: and, for manuscripts that load xeCJK, xeCJK (which loads ctexhook from
#: texlive-lang-chinese) and the IPAex fonts.
JAPANESE_PACKAGES = (
    "latex-cjk-common",
    "latex-cjk-japanese-wadalab",
    "fonts-noto-cjk",
    "texlive-lang-cjk",
    "texlive-lang-chinese",
    "fonts-ipaexfont",
)
JAPANESE_SMOKE_HEADER = "# Japanese manuscripts (operator decision, 2026-12-17)"


def _japanese_smoke_run(image: str) -> str:
    """The RUN instruction after the Japanese smoke header, comments dropped."""
    smoke = _smoke_test_block(image)
    start = smoke.index(JAPANESE_SMOKE_HEADER)
    run = smoke.index("\nRUN ", start)
    end = smoke.find("\n\n", run)
    return smoke[run : end if end != -1 else None].strip()


@pytest.mark.parametrize("package", JAPANESE_PACKAGES)
def test_shared_apt_list_has_the_japanese_tex_package(package):
    # Arrange
    packages = _apt_packages()
    # Act
    listed = package in packages
    # Assert
    assert listed, f"{SHARED_APT_LIST.name} does not list {package}"


@pytest.mark.parametrize("image", sorted(IMAGES))
def test_smoke_test_compiles_japanese_with_both_engines(image):
    # Arrange
    run = _japanese_smoke_run(image)
    # Act
    found = (
        re.search(
            r"\bpdflatex -interaction=nonstopmode -halt-on-error ja-pdflatex\.tex", run
        )
        is not None,
        "\\usepackage{CJKutf8}" in run,
        re.search(
            r"\bxelatex -interaction=nonstopmode -halt-on-error ja-xelatex\.tex", run
        )
        is not None,
        "\\usepackage{xeCJK}" in run,
        re.search(
            r"\bxelatex -interaction=nonstopmode -halt-on-error ja-noto\.tex", run
        )
        is not None,
        "\\setmainfont{Noto Serif CJK JP}" in run
        and "\\setsansfont{Noto Sans CJK JP}" in run,
        "日本語のテスト" in run,
    )
    # Assert
    assert found == (True, True, True, True, True, True, True), run


def test_dev_and_prod_japanese_smoke_tests_are_identical():
    # Arrange
    # Act
    runs = {image: _japanese_smoke_run(image) for image in IMAGES}
    # Assert
    assert runs["dev"] == runs["prod"]


def test_leaf_baseline_is_installed_by_both_images():
    # Arrange
    baseline = _apt_packages(LEAF_BASELINE)
    # Act
    not_installed = sorted(set(baseline) - set(_apt_packages()))
    # Assert
    assert not_installed == [], (
        f"{LEAF_BASELINE.name} names packages {SHARED_APT_LIST.name} "
        f"does not install: {not_installed}"
    )


def test_xlsx2csv_is_a_declared_hub_dependency():
    # Arrange
    pyproject = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    # Act
    declared = any(
        re.match(r"xlsx2csv\b", requirement)
        for requirement in pyproject["project"]["dependencies"]
    )
    # Assert
    assert declared, "pyproject.toml no longer declares xlsx2csv (writer's table tool)"
