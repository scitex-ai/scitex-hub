"""Every deploy entrypoint migrates the tenant stores and dies if that fails.

A Clew release can declare a new store column; tenant logins may not add it,
so until ``manage.py migrate_tenant_stores`` runs as the store owner every
such store refuses to open (the 2026-12-13 Writer compile outage). The
entrypoints run it after ``run_migrations`` and before ``exec "$@"`` starts
the server, as a plain statement so ``set -e`` turns its failure into a
failed boot.

The shell behaviour is exercised for real: the shipped ``django.src`` runs
in bash against a project directory whose ``manage.py`` succeeds or fails.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "deployment/docker/common/lib"
ENTRYPOINTS = (
    "deployment/docker/docker_dev/entrypoint.sh",
    "deployment/docker/common/scripts/entrypoint-dev.sh",
    "deployment/docker/common/scripts/entrypoint-prod.sh",
    "deployment/docker/docker_prod/entrypoint.sh",
)
CALL = re.compile(r"(?m)^run_tenant_store_migrations[ \t]*$")


def _live_lines(script: str) -> list[str]:
    return [line for line in script.splitlines() if not line.lstrip().startswith("#")]


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
def test_entrypoint_calls_the_migration_as_a_top_level_statement(entrypoint):
    # Arrange
    script = "\n".join(_live_lines((ROOT / entrypoint).read_text()))
    # Act
    calls = CALL.findall(script)
    # Assert
    assert len(calls) == 1, f"{entrypoint} must call it once, unguarded"


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
def test_entrypoint_migrates_after_django_and_before_serving(entrypoint):
    # Arrange
    script = "\n".join(_live_lines((ROOT / entrypoint).read_text()))
    # Act
    order = (
        script.index("run_migrations"),
        CALL.search(script).start(),
        script.rindex('exec "$@"'),
    )
    # Assert
    assert order == tuple(sorted(order)), order


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
def test_entrypoint_aborts_on_error(entrypoint):
    # Arrange
    script = (ROOT / entrypoint).read_text()
    # Act
    errexit = re.search(r"(?m)^set -e", script)
    # Assert
    assert errexit is not None


def test_dev_migration_is_not_behind_the_hot_reload_sentinel():
    # Arrange
    script = (ROOT / "deployment/docker/docker_dev/entrypoint.sh").read_text()
    sentinel_block = script[
        script.index('if [ ! -f "$MIGRATION_SENTINEL" ]') : script.index(
            "wait_for_database # Still wait for DB to be ready\nfi"
        )
    ]
    # Act
    inside = CALL.search(sentinel_block)
    # Assert
    assert inside is None


def _boot(tmp_path: Path, manage_exit: int, with_run_timed: bool):
    """Run django.src's step under `set -e`, then 'serve' (print SERVED)."""
    (tmp_path / "manage.py").write_text(
        "import sys\n"
        "assert sys.argv[1:] == ['migrate_tenant_stores'], sys.argv\n"
        f"sys.exit({manage_exit})\n"
    )
    logs = tmp_path / "logs"
    logs.mkdir()
    timed = (
        f'source "{LIB}/logging.src" 2>/dev/null; LOG_DIR="{logs}"; '
        if with_run_timed
        else ""
    )
    script = (
        f'{timed}source "{LIB}/django.src"; set -e; '
        "run_tenant_store_migrations; echo SERVED"
    )
    return subprocess.run(
        ["bash", "-c", script],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        # `python` in django.src is this interpreter, whatever PATH CI has.
        env={
            **os.environ,
            "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}",
        },
    )


@pytest.mark.parametrize("with_run_timed", [True, False])
def test_failed_migration_stops_the_boot(tmp_path, with_run_timed):
    # Arrange
    manage_exit = 1
    # Act
    result = _boot(tmp_path, manage_exit, with_run_timed)
    # Assert
    assert (result.returncode != 0, "SERVED" in result.stdout) == (True, False)


@pytest.mark.parametrize("with_run_timed", [True, False])
def test_successful_migration_lets_the_boot_continue(tmp_path, with_run_timed):
    # Arrange
    manage_exit = 0
    # Act
    result = _boot(tmp_path, manage_exit, with_run_timed)
    # Assert
    assert (result.returncode, "SERVED" in result.stdout) == (0, True), result
