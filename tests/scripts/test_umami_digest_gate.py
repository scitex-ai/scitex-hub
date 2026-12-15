#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The forced-command gate for the umami-digest SSH key refuses what it must.

The gate runs on the database host as the SSH key's forced command. These tests
run the real script with real stdin; the refusals happen before any docker call,
and the accept case is shown by the gate reaching ``docker`` (absent from PATH).
"""

import shutil
import subprocess
from pathlib import Path

import pytest

GATE = (
    Path(__file__).resolve().parents[2]
    / "deployment/docker/common/postgres/umami-digest-ssh-gate.sh"
)


def _run_gate(stdin: bytes, tmp_path: Path) -> subprocess.CompletedProcess:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for tool in ("head", "wc", "tr", "cut", "printf"):
        found = shutil.which(tool)
        if found:
            (bin_dir / tool).symlink_to(found)
    return subprocess.run(
        ["/bin/sh", str(GATE)],
        input=stdin,
        capture_output=True,
        env={"PATH": str(bin_dir)},
        timeout=10,
    )


@pytest.mark.parametrize(
    "sql", [b"\\! id", b"  \n\t\\! id", b"\\c postgres", b"\\copy x to '/tmp/x'"]
)
def test_gate_refuses_psql_meta_commands(sql, tmp_path):
    # Arrange
    stdin = sql
    # Act
    out = _run_gate(stdin, tmp_path)
    # Assert
    assert out.returncode == 2 and b"meta-commands refused" in out.stderr


def test_gate_refuses_empty_input(tmp_path):
    # Arrange
    stdin = b" \n\n"
    # Act
    out = _run_gate(stdin, tmp_path)
    # Assert
    assert out.returncode == 2 and b"empty input" in out.stderr


def test_gate_refuses_input_over_64_kib(tmp_path):
    # Arrange
    stdin = b"select 1;" + b" " * 70_000
    # Act
    out = _run_gate(stdin, tmp_path)
    # Assert
    assert out.returncode == 2 and b"over 65536 bytes" in out.stderr


def test_gate_passes_plain_sql_on_to_docker(tmp_path):
    # Arrange
    stdin = b"\nwith ev as (select 1) select json_build_object('n', 1);\n"
    # Act
    out = _run_gate(stdin, tmp_path)
    # Assert
    assert out.returncode == 127 and b"docker" in out.stderr
