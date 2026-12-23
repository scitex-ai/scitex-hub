#!/usr/bin/env python3
# stx-allow-file: STX-S001, STX-S003  (reason: CI tooling that runs without the packages, not an analysis)
"""Keep one issue about the daily run with the newest packages.

Called by .github/workflows/newest-packages.yml. A failed run opens the issue,
or rewrites the open one; a green run closes it. The text names the failing
tests and every package whose version differs from .github/ci/constraints.txt.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import xml.etree.ElementTree as ElementTree
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

TITLE = "The Hub's tests fail with the newest packages"
CONSTRAINTS = Path(__file__).with_name("constraints.txt")
MAX_TESTS = 100
INSTALLERS = {"pip", "setuptools", "wheel"}  # come with the environment, never pinned
OWN = re.compile(r"^(scitex|figrecipe|crossref-local|openalex-local|socialia)\b")


def pinned_versions(text: str, python: str) -> dict[str, str]:
    """The constraints that apply to one Python version, as name -> version."""
    environment = {"python_version": python, "python_full_version": f"{python}.99"}
    pins = {}
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        requirement = Requirement(line)
        if requirement.marker and not requirement.marker.evaluate(environment):
            continue
        name = canonicalize_name(requirement.name)
        pins[name] = next(iter(requirement.specifier)).version
    return pins


def installed_versions(freeze: str) -> dict[str, str]:
    lines = (line.partition("==") for line in freeze.splitlines() if "==" in line)
    return {canonicalize_name(name): version for name, _, version in lines}


def changed_packages(artifacts: Path, constraints: str) -> list[str]:
    """Table rows ``| package | tested in CI | newest |``, our own first."""
    rows = set()
    for freeze in artifacts.glob("newest-packages-py*/versions.txt"):
        python = freeze.parent.name.removeprefix("newest-packages-py")
        pins = pinned_versions(constraints, python)
        for name, version in installed_versions(freeze.read_text()).items():
            if name not in INSTALLERS and pins.get(name) != version:
                rows.add((name, pins.get(name, "not installed"), version))
    ordered = sorted(rows, key=lambda row: (not OWN.match(row[0]), row))
    return [f"| {name} | {old} | {new} |" for name, old, new in ordered]


def failing_tests(artifacts: Path) -> dict[str, list[str]]:
    """Failing test -> the Python versions it fails on."""
    failures: dict[str, list[str]] = {}
    for report in sorted(artifacts.glob("newest-packages-py*/junit.xml")):
        python = report.parent.name.removeprefix("newest-packages-py")
        for case in ElementTree.parse(report).iter("testcase"):
            if case.find("failure") is None and case.find("error") is None:
                continue
            versions = failures.setdefault(
                f"{case.get('classname')}::{case.get('name')}", []
            )
            if python not in versions:
                versions.append(python)
    return dict(sorted(failures.items()))


def body(artifacts: Path, constraints: str, results: list[str], run_url: str) -> str:
    failures = failing_tests(artifacts)
    tests = [
        f"- `{name.replace('`', '')}` ({', '.join(versions)})"
        for name, versions in list(failures.items())[:MAX_TESTS]
    ]
    if len(failures) > MAX_TESTS:
        tests.append(f"- and {len(failures) - MAX_TESTS} more")
    if not tests:
        tests = ["No test report names a failure: see the run (install or build)."]
    packages = changed_packages(artifacts, constraints)
    table = ["| Package | Tested in CI | Newest |", "|---|---|---|", *packages]
    return "\n".join(
        [
            "Pull requests are not affected: they test with the versions in "
            "`.github/ci/constraints.txt`. This issue is rewritten by the daily "
            "run and closes itself when that run is green.",
            "",
            f"Latest run: {run_url}",
            *[f"- {result.replace('=', ': ')}" for result in results],
            "",
            f"## Failing tests ({len(failures)})",
            "",
            *tests,
            "",
            f"## Packages that differ ({len(packages)})",
            "",
            *(table if packages else ["None recorded."]),
            "",
            "How to take new versions: `docs/development/ci-package-versions.md`.",
        ]
    )


def gh(*arguments: str, text: str | None = None) -> str:
    return subprocess.run(
        ["gh", *arguments], input=text, check=True, stdout=subprocess.PIPE, text=True
    ).stdout


def open_issue() -> str | None:
    search = ("--state", "open", "--search", f'in:title "{TITLE}"')
    found = json.loads(gh("issue", "list", *search, "--json", "number,title"))
    return next((str(i["number"]) for i in found if i["title"] == TITLE), None)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--run-url", required=True)
    parser.add_argument(
        "--result", action="append", required=True, metavar="JOB=RESULT"
    )
    arguments = parser.parse_args()
    number = open_issue()
    if all(result.endswith("=success") for result in arguments.result):
        if number:
            comment = f"Green again: {arguments.run_url}"
            gh("issue", "close", number, "--comment", comment)
        return 0
    text = body(
        arguments.artifacts,
        CONSTRAINTS.read_text(),
        arguments.result,
        arguments.run_url,
    )
    if number:
        gh("issue", "edit", number, "--body-file", "-", text=text)
    else:
        gh("issue", "create", "--title", TITLE, "--body-file", "-", text=text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
