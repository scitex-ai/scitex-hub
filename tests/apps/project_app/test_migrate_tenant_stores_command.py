"""``manage.py migrate_tenant_stores`` without a store cluster.

The command runs at every boot. A deployment with no provisioning identity
has no tenant stores, so it must pass quietly; one whose store database cannot
be reached must fail (non-zero) without printing the DSN. The migration of
real tenant stores is covered by tests/security/test_tenant_store_migration.py
against a disposable cluster.
"""

import os
import subprocess
import sys
from io import StringIO
from pathlib import Path

from django.core.management import CommandError, call_command
from django.test import override_settings

ROOT = Path(__file__).resolve().parents[3]
# A port nothing listens on: connecting fails fast and contacts no store.
SECRET = "not-a-real-secret"  # pragma: allowlist secret
UNREACHABLE = f"postgresql://migrator:{SECRET}@127.0.0.1:9/stores?connect_timeout=2"


def _run(provisioner_dsn: str):
    """(error text or None, stdout, stderr) of one in-process command run."""
    out, err = StringIO(), StringIO()
    with override_settings(SCITEX_STORE_PROVISIONER_SECRET=provisioner_dsn):
        try:
            call_command("migrate_tenant_stores", stdout=out, stderr=err)
        except CommandError as exc:
            return str(exc), out.getvalue(), err.getvalue()
    return None, out.getvalue(), err.getvalue()


def test_without_a_provisioner_the_command_succeeds_and_says_why():
    # Arrange
    dsn = ""
    # Act
    error, out, err = _run(dsn)
    # Assert
    assert (error, out, "not set" in err) == (None, "", True)


def test_an_unreachable_store_database_fails_the_command():
    # Arrange
    dsn = UNREACHABLE
    # Act
    error, _out, _err = _run(dsn)
    # Assert
    assert error is not None and "migration failed" in error


def test_the_failure_does_not_quote_the_dsn():
    # Arrange
    dsn = UNREACHABLE
    # Act
    reported = "".join(part or "" for part in _run(dsn))
    # Assert
    assert SECRET not in reported


def test_a_failure_exits_the_manage_py_process_non_zero(tmp_path):
    # Arrange
    env = {
        **os.environ,
        "SCITEX_HUB_STORE_PROVISIONER_DSN": UNREACHABLE,
    }
    # Act
    result = subprocess.run(
        [sys.executable, "manage.py", "migrate_tenant_stores"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    # Assert
    assert result.returncode == 1, result.stderr[-2_000:]
