#!/usr/bin/env python3
"""Dev django overlays: the -f list is built from files, and nothing is lost.

2026-12-12: a Live Paper rollout rebuilt django's compose -f list by hand from
the container label, read it with ``while read`` without a final newline, and
silently dropped the last file -- another agent's Writer bind. These tests pin
deployment/dev/dev_django_overlays.py: the list is base files + one file per
role; a list that lost its last entry, or a container that reports one, fails
loudly; another role's version changing is a failure, not a footnote.

Real files in a temporary directory; no mocks. One assertion per test.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL = REPO_ROOT / "deployment" / "dev" / "dev_django_overlays.py"
_spec = importlib.util.spec_from_file_location("dev_django_overlays", TOOL)
overlays = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(overlays)


def _role(directory: Path, role: str, dist: str = "", version: str = "") -> Path:
    path = directory / f"{role}.compose.json"
    path.write_text(
        json.dumps(
            {
                "x-scitex-overlay": {
                    "role": role,
                    "distribution": dist,
                    "version": version,
                },
                "services": {"django": {"volumes": []}},
            }
        )
    )
    return path


@pytest.fixture
def world(tmp_path):
    base = [tmp_path / "docker-compose.yml", tmp_path / "private.yml"]
    for path in base:
        path.write_text("services: {}\n")
    (tmp_path / "overlays").mkdir()
    d = tmp_path / "overlays"
    # No final newline: the shape that lost a file before.
    (d / "base-config-files.txt").write_text("\n".join(str(p) for p in base))
    _role(d, "writer", "scitex-writer", "2.51.20")
    _role(d, "live-paper", "scitex-live-paper", "0.5.38")
    return d, [str(p) for p in base]


def test_a_list_without_a_final_newline_keeps_its_last_entry():
    # Arrange
    text = "/a.yml\n/b.yml\n/writer.compose.json"
    # Act
    lines = overlays.split_lines(text)
    # Assert
    assert lines == ["/a.yml", "/b.yml", "/writer.compose.json"]


def test_the_list_is_the_base_files_then_every_role_in_name_order(world):
    # Arrange
    d, base = world
    # Act
    files = overlays.compose_files(d)
    # Assert
    assert files == base + [
        str(d / "live-paper.compose.json"),
        str(d / "writer.compose.json"),
    ]


def test_an_f_list_that_lost_its_last_entry_fails_loudly(world):
    # Arrange: what `while read` over a newline-less list produced.
    d, _ = world
    files = overlays.compose_files(d)
    args = [a for f in files[:-1] for a in ("-f", f)]
    # Act + Assert: refused, naming the problem.
    with pytest.raises(overlays.OverlayError, match='writer\\.compose\\.json'):
        overlays.check_complete(files, args)


def test_a_complete_f_list_passes(world):
    # Arrange
    d, _ = world
    files = overlays.compose_files(d)
    # Act
    result = overlays.check_complete(files, [a for f in files for a in ("-f", f)])
    # Assert
    assert result is None


def test_a_container_that_reports_one_file_fewer_fails_loudly(world):
    # Arrange
    d, _ = world
    files = overlays.compose_files(d)
    # Act + Assert: refused, naming the problem.
    with pytest.raises(overlays.OverlayError, match='lost'):
        overlays.check_label(files, ",".join(files[:-1]))


def test_another_roles_version_changing_is_a_problem():
    # Arrange
    before = {
        "writer": ("scitex-writer", "2.51.20"),
        "live-paper": ("scitex-live-paper", "0.5.38"),
    }
    after = {
        "writer": ("scitex-writer", "2.51.4"),
        "live-paper": ("scitex-live-paper", "0.5.39"),
    }
    # Act
    problems = overlays.check_versions(before, after, "live-paper", "0.5.39")
    # Assert
    assert problems == [
        "writer: scitex-writer changed 2.51.20 -> 2.51.4 (not this role)"
    ]


def test_the_applied_role_must_reach_its_declared_version():
    # Arrange
    before = {"live-paper": ("scitex-live-paper", "0.5.38")}
    after = {"live-paper": ("scitex-live-paper", "0.5.38")}
    # Act
    problems = overlays.check_versions(before, after, "live-paper", "0.5.39")
    # Assert
    assert problems == ["live-paper: scitex-live-paper is 0.5.38, expected 0.5.39"]


def test_installing_a_role_file_keeps_the_previous_one(world, tmp_path):
    # Arrange
    d, _ = world
    new = _role(tmp_path, "live-paper", "scitex-live-paper", "0.5.39")
    # Act
    target, previous = overlays.install_role_file(d, "live-paper", new, "STAMP")
    # Assert
    assert (
        json.loads(target.read_text())["x-scitex-overlay"]["version"],
        json.loads(previous.read_text())["x-scitex-overlay"]["version"],
    ) == ("0.5.39", "0.5.38")


def test_a_file_declaring_another_role_is_refused(world, tmp_path):
    # Arrange
    d, _ = world
    other = _role(tmp_path, "writer", "scitex-writer", "9.9.9")
    # Act + Assert: refused, naming the problem.
    with pytest.raises(overlays.OverlayError, match="not\\ 'live\\-paper'"):
        overlays.install_role_file(d, "live-paper", other, "STAMP")


def test_a_role_file_without_its_block_is_refused(world):
    # Arrange
    d, _ = world
    (d / "stray.compose.json").write_text(json.dumps({"services": {"django": {}}}))
    # Act + Assert: refused, naming the problem.
    with pytest.raises(overlays.OverlayError, match='x\\-scitex\\-overlay'):
        overlays.compose_files(d)


def test_a_role_file_also_listed_as_a_base_file_is_refused(world):
    # Arrange
    d, base = world
    (d / "base-config-files.txt").write_text(
        "\n".join(base + [str(d / "writer.compose.json")]) + "\n"
    )
    # Act + Assert: refused, naming the problem.
    with pytest.raises(overlays.OverlayError, match='also\\ listed\\ as\\ base'):
        overlays.compose_files(d)


def test_the_command_exits_non_zero_when_the_directory_is_not_set_up(tmp_path, capsys):
    # Arrange
    empty = tmp_path / "none"
    empty.mkdir()
    # Act
    code = overlays.main(["--overlays", str(empty), "show"])
    # Assert
    assert (code, "base-config-files.txt missing" in capsys.readouterr().err) == (
        2,
        True,
    )


def test_recreate_refuses_loudly_when_the_directory_is_not_set_up(tmp_path, capsys):
    # Arrange: the rollback line every apply writes names this command.
    empty = tmp_path / "none"
    empty.mkdir()
    lock = tmp_path / "compose.lock"
    # Act
    code = overlays.main(["--overlays", str(empty), "--lock", str(lock), "recreate"])
    # Assert
    assert (code, "base-config-files.txt missing" in capsys.readouterr().err) == (
        2,
        True,
    )


def test_the_recreate_is_forced_even_when_the_binds_did_not_change(world):
    # Arrange: moving an overlay into a role file keeps every bind, so a plain
    # `up` keeps the old container and its label (dev, 2026-12-13).
    d, _ = world
    files = overlays.compose_files(d)
    # Act
    command = overlays.compose_up("p", "/w", [a for f in files for a in ("-f", f)], "django")
    # Assert
    assert command[command.index("up"):] == [
        "up", "-d", "--no-deps", "--no-build", "--force-recreate",
        "--wait", "--wait-timeout", "360", "django",
    ]
