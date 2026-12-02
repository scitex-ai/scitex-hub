"""Unit checks of the read-only Live Paper route's two rules.

The HTTP behaviour (visibility, refused writes) is pinned through the full
stack in ``tests/security/test_public_live_paper_readonly.py``.
"""

import pytest

pytest.importorskip("scitex_live_paper", reason="scitex-live-paper not installed")

from apps.workspace.live_paper_app.mount import bundle_directory  # noqa: E402
from apps.workspace.live_paper_app.public import (  # noqa: E402
    READ_ENDPOINTS,
    is_read_endpoint,
)


@pytest.mark.parametrize(
    "endpoint",
    ["api/comments", "api/event-log", "api/claim/verify", "api/claims/verify"],
)
def test_writing_and_reverifying_endpoints_are_not_read_endpoints(endpoint):
    # Arrange
    served = READ_ENDPOINTS
    # Act
    included = endpoint in served
    # Assert
    assert included is False


def test_no_port_adapter_is_listed_as_a_fixed_read_endpoint():
    # Arrange
    served = READ_ENDPOINTS
    # Act
    ports = [name for name in served if name.startswith("api/port")]
    # Assert
    assert ports == []


def test_the_figure_port_is_served():
    # Arrange
    endpoint = "api/port/figure/fig1"
    # Act
    served = is_read_endpoint(endpoint)
    # Assert
    assert served is True


@pytest.mark.parametrize(
    "endpoint",
    [
        "api/port/snippet/x",
        "api/port/claim-graph/x",
        "api/port/figure/",
        "api/port/figure/a/b",
        "api/port/figurex",
    ],
)
def test_other_ports_and_malformed_figure_ids_are_not_served(endpoint):
    # Arrange
    # Act
    served = is_read_endpoint(endpoint)
    # Assert
    assert served is False


def test_template_bundle_location_wins_over_the_project_root(tmp_path):
    # Arrange
    (tmp_path / "claims.json").write_text("[]")
    bundle = tmp_path / "data/live_paper/bundle"
    bundle.mkdir(parents=True)
    (bundle / "claims.json").write_text("[]")
    # Act
    directory = bundle_directory(tmp_path)
    # Assert
    assert directory == bundle


def test_project_root_bundle_is_used_without_a_template_bundle(tmp_path):
    # Arrange
    (tmp_path / "claims.json").write_text("[]")
    # Act
    directory = bundle_directory(tmp_path)
    # Assert
    assert directory == tmp_path


def test_project_without_a_bundle_resolves_to_its_root(tmp_path):
    # Arrange
    (tmp_path / "data").mkdir()
    # Act
    directory = bundle_directory(tmp_path)
    # Assert
    assert directory == tmp_path
