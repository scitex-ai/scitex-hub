"""The helper's config refuses unsafe or incomplete values (fail closed)."""

from __future__ import annotations

import pytest
from scitex_jupyter_helper import config as config_mod


def test_a_complete_config_parses(host):
    # Arrange
    data = host.config_dict()
    # Act
    cfg = config_mod.parse(data)
    # Assert
    assert cfg.uid_min == 20000


@pytest.mark.parametrize(
    "overrides",
    [
        {"hub_uid": 20005},  # hub uid inside the job uid range
        {"gid_min": 30000, "gid_max": 40000},  # gid range overlaps uid range
        {"sif_sha256": "abc"},
        {"sif_sha256": "A" * 64},
        {"data_root": "relative/path"},
        {"data_root": "/opt/../etc"},
        {"node": "node01;rm"},
        {"uid_min": 0},
        {"surprise": 1},
        {"client_uids": [20005]},  # an extra client inside the job uid range
        {"client_uids": [True]},
        {"client_uids": 0},
        {"compute_home_root": "relative/homes"},
    ],
)
def test_unsafe_values_are_refused(host, overrides):
    # Arrange
    data = host.config_dict(**overrides)
    # Act
    # Assert
    with pytest.raises(config_mod.ConfigError):
        config_mod.parse(data)


def test_a_missing_binary_entry_is_refused(host):
    # Arrange
    data = host.config_dict()
    del data["bin"]["sbatch"]
    # Act
    # Assert
    with pytest.raises(config_mod.ConfigError, match="bin"):
        config_mod.parse(data)


def test_a_config_writable_by_others_is_refused_when_checked(host, tmp_path):
    # Arrange
    path = tmp_path / "config.toml"
    path.write_text("hub_uid = 1000\n")
    path.chmod(0o666)
    # Act
    # Assert
    with pytest.raises(config_mod.ConfigError, match="root"):
        config_mod.load(path, check_owner=True)


def test_a_missing_pids_cap_is_refused(host):
    # Arrange
    data = host.config_dict()
    del data["caps"]["max_pids"]
    # Act
    # Assert
    with pytest.raises(config_mod.ConfigError, match="max_pids"):
        config_mod.parse(data)
