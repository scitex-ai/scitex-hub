"""The status page names the shared Workspace image by its version, not its link.

Real files under tmp_path; no mocks.
"""

from __future__ import annotations

from django.test import override_settings

from apps.infra.public_app.views.status.compute_resources import _get_sif_metadata

VERSION = "sac-scitex-2026-1222-064419"


def test_the_status_shows_the_version_the_shared_link_points_at(tmp_path):
    # Arrange
    (tmp_path / f"{VERSION}.sif").write_bytes(b"SIF")
    link = tmp_path / "current-sandbox"
    link.symlink_to(f"{VERSION}.sif")
    # Act
    with override_settings(SINGULARITY_IMAGE_PATH=str(link)):
        shown = _get_sif_metadata()["image_id"]
    # Assert
    assert shown == VERSION
