#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/config/test_newest_packages_issue.py
"""The daily run with the newest packages keeps exactly one issue.

The script runs as CI runs it, against a small local `gh` program that answers
`issue list` from a file and records every call.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / ".github/ci/newest_packages_issue.py"
TITLE = "The Hub's tests fail with the newest packages"
RUN_URL = "https://example.invalid/run/1"
JUNIT = """<testsuites><testsuite>
<testcase classname="tests.config.test_a" name="test_ok"/>
<testcase classname="tests.config.test_a" name="test_bad"><failure>x</failure></testcase>
<testcase classname="tests.config.test_b" name="test_err"><error>x</error></testcase>
</testsuite></testsuites>"""
GH = """import json, os, sys
stdin = sys.stdin.read() if "-" in sys.argv else ""
with open(os.environ["CALLS"], "a") as stream:
    stream.write(json.dumps([sys.argv[1:], stdin]) + "\\n")
if sys.argv[1:3] == ["issue", "list"]:
    print(os.environ["OPEN_ISSUES"])
"""


@pytest.fixture
def report(tmp_path):
    """Run the script; return the `gh` calls after the search."""
    program = tmp_path / "bin" / "gh"
    program.parent.mkdir()
    program.write_text(f"#!{sys.executable}\n{GH}")
    program.chmod(0o700)
    artifacts = tmp_path / "newest"
    for python in ("3.11", "3.12"):
        directory = artifacts / f"newest-packages-py{python}"
        directory.mkdir(parents=True)
        (directory / "junit.xml").write_text(JUNIT)
        (directory / "versions.txt").write_text(
            "aaa-new-helper==1.0\nscitex-writer==999.0\n"
        )

    def run(result: str, open_issues: list[dict]) -> list:
        calls = tmp_path / "calls.jsonl"
        subprocess.run(
            [sys.executable, str(SCRIPT), "--artifacts", str(artifacts)]
            + ["--run-url", RUN_URL, "--result", f"pytest matrix={result}"],
            env={
                **os.environ,
                "PATH": f"{program.parent}{os.pathsep}{os.defpath}",
                "CALLS": str(calls),
                "OPEN_ISSUES": json.dumps(open_issues),
            },
            check=True,
            timeout=30,
        )
        return [json.loads(line) for line in calls.read_text().splitlines()][1:]

    return run


def test_a_failed_run_opens_an_issue_when_none_is_open(report):
    # Arrange
    other = [{"number": 3, "title": f"{TITLE}, again"}]
    # Act
    calls = report("failure", other)
    # Assert
    assert [args[:4] for args, _ in calls] == [["issue", "create", "--title", TITLE]]


def test_a_failed_run_rewrites_the_open_issue(report):
    # Arrange
    already_open = [{"number": 7, "title": TITLE}]
    # Act
    calls = report("failure", already_open)
    # Assert
    assert [args[:3] for args, _ in calls] == [["issue", "edit", "7"]]


def test_a_green_run_closes_the_open_issue(report):
    # Arrange
    already_open = [{"number": 7, "title": TITLE}]
    # Act
    calls = report("success", already_open)
    # Assert
    assert [args[:3] for args, _ in calls] == [["issue", "close", "7"]]


def test_a_green_run_without_an_issue_does_nothing(report):
    # Arrange
    none_open = []
    # Act
    calls = report("success", none_open)
    # Assert
    assert calls == []


def test_the_issue_names_each_failing_test_once_with_its_python_versions(report):
    # Arrange
    calls = report("failure", [])
    # Act
    tests = [line for line in calls[0][1].splitlines() if line.startswith("- `")]
    # Assert
    assert tests == [
        "- `tests.config.test_a::test_bad` (3.11, 3.12)",
        "- `tests.config.test_b::test_err` (3.11, 3.12)",
    ]


def test_the_issue_lists_the_packages_that_differ_our_own_first(report):
    # Arrange
    calls = report("failure", [])
    # Act
    rows = [line for line in calls[0][1].splitlines() if line.endswith(".0 |")]
    # Assert
    assert [row.split("|")[1].strip() for row in rows] == [
        "scitex-writer",
        "aaa-new-helper",
    ]


# EOF
