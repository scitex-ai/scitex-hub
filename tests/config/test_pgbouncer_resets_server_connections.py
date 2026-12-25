#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pgbouncer must reset each server connection before another client uses it.

WHY: in transaction mode one server connection serves many clients in turn.
On 2026-12-05 a session-level `SET default_transaction_read_only = on`, run in
a Django shell through the pooler, stayed on two shared server connections, and
other clients' writes on them failed with ReadOnlySqlTransaction for ~30
minutes, until server_lifetime recycled them.

The fix is two lines, and both are needed: pgbouncer sends server_reset_query
in transaction mode only when server_reset_query_always = 1. They sit after the
tracking lines so the file reads in the order pgbouncer applies things: accept
and track the client's parameters, then reset the connection between clients.

The ini is RESTART-ONLY, and rebuild.sh never recreates pgbouncer, so the
deploy must say when the running pooler is on an older ini, and nothing in the
repo may reload it.
"""

from __future__ import annotations

import re

import pytest

from ._compose_helpers import REPO_ROOT

INI = REPO_ROOT / "deployment" / "docker" / "common" / "pgbouncer" / "pgbouncer.ini"
REBUILD_SH = REPO_ROOT / "scripts" / "deploy" / "rebuild.sh"
LIVE_CHECK = REPO_ROOT / "scripts" / "deploy" / "check_pgbouncer_config_live.sh"

ORDERED_KEYS = (
    "ignore_startup_parameters",
    "track_extra_parameters",
    "server_reset_query",
    "server_reset_query_always",
)


def active_settings(text: str) -> list[tuple[int, str, str]]:
    """(line number, key, value) for every uncommented `key = value` line."""
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith((";", "#", "[")) or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        found.append((n, key.strip(), value.strip()))
    return found


def values_of(text: str, key: str) -> list[str]:
    return [v for _, k, v in active_settings(text) if k == key]


def code_lines(text: str) -> list[str]:
    return [
        ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")
    ]


RELOAD_PATTERNS = (
    re.compile(r"pgbouncer\S*\s+(-R\b|--reboot\b)"),
    re.compile(r"\b(SIG)?HUP\b"),
    re.compile(r"\bRELOAD\b"),
)


def find_pgbouncer_reloads(text: str) -> list[str]:
    return [
        ln.strip()
        for ln in code_lines(text)
        if "pgbouncer" in ln.lower() and any(p.search(ln) for p in RELOAD_PATTERNS)
    ]


# ---------------------------------------------------------------------------
# Controls: the parser must skip comments, and the reload detector must fire
# ---------------------------------------------------------------------------


def test_parser_ignores_a_commented_setting():
    # Arrange
    text = ";; server_reset_query_always = 1\n"
    # Act
    found = values_of(text, "server_reset_query_always")
    # Assert
    assert found == []


def test_parser_reads_an_active_setting():
    # Arrange
    text = "server_reset_query = DISCARD ALL\n"
    # Act
    found = values_of(text, "server_reset_query")
    # Assert
    assert found == ["DISCARD ALL"]


@pytest.mark.parametrize(
    "line",
    [
        "docker kill -s HUP scitex-hub-prod-pgbouncer-1",
        "docker compose kill -s SIGHUP pgbouncer",
        "docker exec pgbouncer pgbouncer -R /etc/pgbouncer/pgbouncer.ini",
        'psql -h pgbouncer -p 6432 pgbouncer -c "RELOAD"',
    ],
)
def test_reload_detector_catches_a_reload(line):
    # Arrange
    text = line
    # Act
    found = find_pgbouncer_reloads(text)
    # Assert
    assert found == [line]


def test_reload_detector_accepts_a_recreate():
    # Arrange
    text = "$COMPOSE_CMD up -d --force-recreate pgbouncer"
    # Act
    found = find_pgbouncer_reloads(text)
    # Assert
    assert found == []


# ---------------------------------------------------------------------------
# The rule
# ---------------------------------------------------------------------------


def test_pool_mode_is_transaction():
    """The reason for the reset; if this changes, revisit the reset too."""
    # Arrange
    text = INI.read_text()
    # Act
    found = values_of(text, "pool_mode")
    # Assert
    assert found == ["transaction"]


def test_server_reset_query_is_discard_all_exactly_once():
    # Arrange
    text = INI.read_text()
    # Act
    found = values_of(text, "server_reset_query")
    # Assert
    assert found == ["DISCARD ALL"], (
        f"server_reset_query values: {found}. It must be exactly `DISCARD ALL`: "
        "RESET ALL leaves SET ROLE, temp tables, advisory locks and LISTEN on a "
        "shared server connection, and an empty value turns the reset off."
    )


def test_server_reset_query_always_is_on_exactly_once():
    # Arrange
    text = INI.read_text()
    # Act
    found = values_of(text, "server_reset_query_always")
    # Assert
    assert found == ["1"], (
        f"server_reset_query_always values: {found}. In transaction mode "
        "pgbouncer sends server_reset_query only when this is 1; without it a "
        "client's session-level SET reaches the next client (2026-12-05)."
    )


def test_reset_lines_follow_the_tracking_lines():
    # Arrange
    text = INI.read_text()
    # Act
    present = [k for _, k, _ in active_settings(text) if k in ORDERED_KEYS]
    # Assert
    assert present == list(ORDERED_KEYS), (
        f"{INI.name} must set each of {ORDERED_KEYS} once, in that order; "
        f"found {present}"
    )


# ---------------------------------------------------------------------------
# Applying it: recreate, never reload
# ---------------------------------------------------------------------------


def test_deploy_checks_pgbouncer_after_the_swap():
    # Arrange
    lines = code_lines(REBUILD_SH.read_text())
    swap = next(
        i for i, ln in enumerate(lines) if "$COMPOSE_CMD up -d --remove-orphans" in ln
    )
    # Act
    after_swap = [
        i
        for i, ln in enumerate(lines)
        if "check_pgbouncer_config_live.sh" in ln and i > swap
    ]
    # Assert
    assert after_swap, (
        "rebuild.sh must run check_pgbouncer_config_live.sh after its `up -d` "
        "swap: that swap leaves pgbouncer running, so an ini change is not live."
    )


def test_live_check_tells_the_operator_to_recreate():
    # Arrange
    text = LIVE_CHECK.read_text()
    # Act
    lines = [ln for ln in code_lines(text) if "--force-recreate pgbouncer" in ln]
    # Assert
    assert lines, f"{LIVE_CHECK.name} must name the recreate command"


def test_no_repo_script_reloads_pgbouncer():
    # Arrange
    candidates = [REPO_ROOT / "Makefile"]
    for base in (REPO_ROOT / "scripts", REPO_ROOT / "deployment"):
        for pattern in ("*.sh", "*.py", "*.yml", "*.yaml", "Makefile", "*.mk"):
            candidates += base.rglob(pattern)
    # Act
    offenders = [
        f"{path.relative_to(REPO_ROOT)}: {line}"
        for path in candidates
        if path.is_file()
        for line in find_pgbouncer_reloads(path.read_text(errors="replace"))
    ]
    # Assert
    assert not offenders, (
        "pgbouncer.ini is restart-only; a reload applies part of it and has "
        "broken the pooler. Recreate the container instead:\n  "
        + "\n  ".join(offenders)
    )
