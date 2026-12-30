"""Verify both Hub images delegate their mapped APT floor to Dev."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deployment/docker"
BASELINE = DOCKER / "leaf-system-deps.apt"
INSTALLER = ROOT / "scripts/deploy/install_image_system_deps.sh"


def _run(mode, baseline, **env_overrides):
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join((str(Path(sys.executable).parent), env["PATH"]))
    env.update(env_overrides)
    return subprocess.run(
        ["/bin/sh", str(INSTALLER), mode, str(baseline)],
        text=True,
        capture_output=True,
        env=env,
        timeout=30,
    )


def test_mapped_image_dependencies_can_be_discovered():
    # Arrange
    baseline = BASELINE

    # Act
    checked = _run("check", baseline)

    # Assert
    assert checked.returncode == 0, checked.stdout + checked.stderr


@pytest.mark.parametrize("mode", ("check", "install"))
def test_missing_package_fails_and_prints_its_name(tmp_path, mode):
    # Arrange
    unavailable = "test-unregistered-hub-system-package"
    baseline = tmp_path / "missing.apt.txt"
    baseline.write_text(f"{unavailable}\n", encoding="utf-8")

    # Act
    checked = _run(mode, baseline)

    # Assert
    assert (checked.returncode, f"! {unavailable}" in checked.stdout) == (1, True)


@pytest.mark.skipif(
    not getattr(os, "geteuid", lambda: 0)(), reason="Never run an APT install as root"
)
def test_install_mode_uses_devs_image_install_command(tmp_path):
    # Arrange
    (tmp_path / "status").touch()

    # Act
    attempted = _run("install", BASELINE, DPKG_ADMINDIR=str(tmp_path))

    # Assert
    assert (attempted.returncode, "install --yes needs root" in attempted.stderr) == (
        1,
        True,
    )


@pytest.mark.parametrize(
    ("stage", "package_install"),
    (
        ("docker_dev/Dockerfile", 'uv pip install --system ".[all]"'),
        ("docker_prod/Dockerfile.prod", "uv pip sync --system --no-cache"),
    ),
)
def test_system_dependency_gate_runs_after_leaf_install(stage, package_install):
    # Arrange
    source = (DOCKER / stage).read_text(encoding="utf-8")
    gate = "RUN /bin/sh /opt/scitex-image-contract/install_image_system_deps.sh"

    # Act
    gate_order = source.index(package_install) < source.index(gate)

    # Assert
    assert gate_order
