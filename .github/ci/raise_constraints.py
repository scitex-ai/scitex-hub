#!/usr/bin/env python3
# stx-allow-file: STX-S001  (reason: CI tooling that runs with only uv installed, not an analysis)
"""Write .github/ci/constraints.txt: the package versions CI tests with.

    make ci-versions                    follow pyproject.toml and the production
                                        pins; keep every other version as it is
    make ci-versions RAISE="scitex-ui"  also raise these packages to the newest
    make ci-versions RAISE=--all        raise everything to the newest

Versions pinned in Dockerfile.prod (and the audit job's scitex-dev) are taken
from there, never chosen here: what CI tests is what production ships. To raise
one of those, change its pin first, then run this command. Needs only uv.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONSTRAINTS = ROOT / ".github/ci/constraints.txt"
DOCKERFILE = ROOT / "deployment/docker/docker_prod/Dockerfile.prod"
AUDIT_WORKFLOW = (
    ROOT / ".github/workflows/scitex-hub-quality-audit-on-ubuntu-latest.yml"
)
OLDEST_PYTHON = "3.11"

_LATER_LAYER = (
    "only a cache anchor in Dockerfile.prod: a later --upgrade install replaces "
    "it, so the image ships the newest version of its build day"
)
#: Pins in Dockerfile.prod that CI does not follow, each with its reason.
#: tests/deployment/test_ci_versions_match_production.py checks both ways.
NOT_FOLLOWED = {
    "scitex": _LATER_LAYER,
    "scitex-io": _LATER_LAYER,
    "scitex-stats": _LATER_LAYER,
    "scitex-plt": _LATER_LAYER,
    "scitex-linter": _LATER_LAYER,
    "scitex-ui": _LATER_LAYER,
    "openalex-local": _LATER_LAYER,
    "crossref-local": _LATER_LAYER,
}

_PIN = re.compile(r'"([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==([0-9][^"]*)"')


def exact_pins(path: Path) -> dict[str, str]:
    """Every quoted ``name[extra]==version`` outside comments."""
    pins: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("#"):
            continue
        for name, version in _PIN.findall(line):
            name = re.sub(r"[-_.]+", "-", name).lower()
            if pins.setdefault(name, version) != version:
                raise ValueError(f"{path.name} pins {name} to two versions")
    return pins


def production_python() -> str:
    """The Python version of the production image, as ``3.12``."""
    match = re.search(
        r"^FROM python:(\d+\.\d+)\S* AS runtime$", DOCKERFILE.read_text(), re.M
    )
    if not match:
        raise ValueError("Dockerfile.prod has no `FROM python:X.Y AS runtime` stage")
    return match.group(1)


def followed_pins() -> list[str]:
    """Production's pins as constraints for the resolver.

    Our own packages have one version for every Python. A third-party pin holds
    from production's Python on: Django 6 does not exist for Python 3.11.
    """
    lines = []
    for name, version in sorted(exact_pins(DOCKERFILE).items()):
        if name in NOT_FOLLOWED:
            continue
        own = name == "figrecipe" or name.startswith("scitex-")
        marker = "" if own else f" ; python_version >= '{production_python()}'"
        lines.append(f"{name}=={version}{marker}")
    return lines + [f"{n}=={v}" for n, v in exact_pins(AUDIT_WORKFLOW).items()]


#: uv calculates for every Python from the oldest on. On 3.14 and later litellm asks
#: for a newer pydantic than pyproject.toml allows; CI and production run 3.11 to 3.13.
OVERRIDES = ["pydantic<2.12"]


def main(arguments: list[str]) -> int:
    if arguments == ["--all"]:
        upgrade = ["--upgrade"]
    elif any(argument.startswith("-") for argument in arguments):
        print(__doc__)
        return 2
    else:
        upgrade = [f"--upgrade-package={name}" for name in arguments]
    with tempfile.TemporaryDirectory() as directory:
        pins = Path(directory) / "production-pins.txt"
        pins.write_text("\n".join(followed_pins()) + "\n", encoding="utf-8")
        overrides = Path(directory) / "overrides.txt"
        overrides.write_text("\n".join(OVERRIDES) + "\n", encoding="utf-8")
        return subprocess.run(
            [
                *("uv", "pip", "compile", "pyproject.toml"),
                *("--extra", "all", "--extra", "dev"),
                *("--constraint", str(pins)),
                *("--override", str(overrides)),
                *("--universal", "--python-version", OLDEST_PYTHON),
                *("--no-annotate", "--quiet"),
                *("--output-file", str(CONSTRAINTS.relative_to(ROOT))),
                *("--custom-compile-command", "make ci-versions"),
                *upgrade,
            ],
            cwd=ROOT,
            check=False,
        ).returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
