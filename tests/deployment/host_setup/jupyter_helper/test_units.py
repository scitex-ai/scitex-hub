"""systemd units and install.sh start the helper in a way `python3 -I` can import.

`python3 -I` ignores PYTHONPATH and does not add the cwd to sys.path, so
`python3 -I -m scitex_jupyter_helper` cannot import an uninstalled package
(found on the first dev install, 2026-12-04). The units must call the entry
script, which adds its fixed root-owned directory itself.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

HELPER_DIR = (
    Path(__file__).resolve().parents[4] / "deployment/host-setup/jupyter-helper"
)
UNITS = sorted((HELPER_DIR / "systemd").glob("*.service"))


@pytest.mark.parametrize("unit", UNITS, ids=lambda p: p.name)
def test_units_call_the_entry_script_not_dash_m(unit):
    # Arrange
    text = unit.read_text()
    # Act
    execs = [
        ln for ln in text.splitlines() if ln.startswith(("ExecStart=", "ExecStartPre="))
    ]
    # Assert
    assert execs and all(
        "-I /usr/local/libexec/scitex-jupyter-helper/scitex-jupyter-helper " in ln
        for ln in execs
    )


def test_install_sh_installs_and_uses_the_entry_script():
    # Arrange
    text = (HELPER_DIR / "install.sh").read_text()
    # Act
    # Assert
    assert (
        '"$LIBEXEC/scitex-jupyter-helper" check-config' in text
        and "-m scitex_jupyter_helper" not in text
    )


def test_the_entry_script_imports_the_package_under_isolated_mode(tmp_path):
    # Arrange: a copy of the entry script pointing at the repo's package dir.
    entry = tmp_path / "entry"
    entry.write_text(
        (HELPER_DIR / "scitex-jupyter-helper")
        .read_text()
        .replace("/usr/local/libexec/scitex-jupyter-helper", str(HELPER_DIR))
    )
    # Act
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            str(entry),
            "check-config",
            "--config",
            str(tmp_path / "none.toml"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    # Assert: it got as far as reading the (missing) config, so the import worked.
    assert proc.returncode == 2 and "config error" in proc.stderr
