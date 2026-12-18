#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Creating a project clones the Writer template from the Hub's own copy.

Seen on dev (2026-12-16): ``POST /new/`` took 10 s, 44 s and 60 s, and one
creation failed, because each new Writer workspace was cloned from GitHub on
the request path; that fetch stalls for about 60 s now and then on the dev
and the production host alike. The Hub now keeps a shallow copy of the
template, fetched in the background, and new workspaces clone from it.

Real git, a local bare repository standing in for the upstream template, real
scitex-writer clone; no network, no mocks.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from apps.infra.project_app.services import template_cache
from apps.infra.project_app.services import writer_template_mirror as mirror

sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "workspace" / "writer_app")
)
from _local_template import MARKER, build_local_writer_template  # noqa: E402


@pytest.fixture
def upstream(tmp_path, settings):
    """A local template upstream and a mirror location; mirror enabled.

    The upstream is named the way scitex-writer reads it (its environment
    variable); the Hub's own setting stays unset, as on a deployment.
    """
    bare = build_local_writer_template(tmp_path / "upstream")
    previous = os.environ.get("SCITEX_WRITER_TEMPLATE_URL")
    os.environ["SCITEX_WRITER_TEMPLATE_URL"] = str(bare)
    settings.SCITEX_WRITER_TEMPLATE_URL = None
    settings.SCITEX_WRITER_TEMPLATE_BRANCH = "main"
    settings.SCITEX_WRITER_TEMPLATE_TAG = None
    settings.SCITEX_WRITER_TEMPLATE_MIRROR = str(tmp_path / "cache" / "writer.git")
    settings.SCITEX_WRITER_TEMPLATE_MIRROR_ENABLED = True
    settings.SCITEX_WRITER_TEMPLATE_MIRROR_REFRESH_SECONDS = 3600
    settings.SCITEX_WRITER_TEMPLATE_MIRROR_MAX_AGE_SECONDS = 86400
    yield bare
    mirror.wait_for_background_refresh(timeout=60)
    if previous is None:
        os.environ.pop("SCITEX_WRITER_TEMPLATE_URL", None)
    else:
        os.environ["SCITEX_WRITER_TEMPLATE_URL"] = previous


def test_first_call_uses_upstream_and_builds_the_copy(upstream):
    # Arrange: a fresh mirror location, no copy yet
    mirror_location = mirror.mirror_path()

    # Act
    first = mirror.writer_template_url()
    mirror.wait_for_background_refresh(timeout=60)
    second = mirror.writer_template_url()

    # Assert
    assert (first, second) == (None, mirror_location.as_uri())


def test_a_workspace_cloned_from_the_copy_is_the_template(upstream, tmp_path):
    # Arrange
    from scitex_writer._project._create import clone_writer_project

    mirror.refresh_mirror()
    workspace = tmp_path / "project" / ".scitex" / "writer"

    # Act
    ok = clone_writer_project(
        str(workspace),
        git_strategy=None,
        branch="main",
        template_url=mirror.writer_template_url(),
    )

    # Assert
    assert (ok, (workspace / MARKER).is_file()) == (True, True)


def test_a_configured_template_url_always_wins(upstream, settings):
    # Arrange
    mirror.refresh_mirror()
    settings.SCITEX_WRITER_TEMPLATE_URL = "https://git.example.org/writer.git"

    # Act
    url = mirror.writer_template_url()

    # Assert
    assert url == "https://git.example.org/writer.git"


def test_a_copy_past_its_maximum_age_is_not_used(upstream, settings):
    # Arrange
    mirror.refresh_mirror()
    stamp_file = mirror.mirror_path() / mirror.STAMP_NAME
    stamp = json.loads(stamp_file.read_text())
    stamp["fetched_at"] -= 2 * 86400
    stamp_file.write_text(json.dumps(stamp))

    # Act
    url = mirror.writer_template_url()

    # Assert
    assert url is None


def test_a_copy_fetched_for_other_refs_is_not_used(upstream, settings):
    # Arrange
    mirror.refresh_mirror()
    settings.SCITEX_WRITER_TEMPLATE_BRANCH = "develop"

    # Act
    url = mirror.writer_template_url()

    # Assert
    assert url is None


def test_without_a_configured_ref_writer_picks_its_own_source(upstream, settings):
    # Arrange: Writer would choose its own ref, which the copy cannot promise.
    mirror.refresh_mirror()
    settings.SCITEX_WRITER_TEMPLATE_BRANCH = None

    # Act
    url = mirror.writer_template_url()

    # Assert
    assert url is None


def test_switched_off_means_writer_default(upstream, settings):
    # Arrange
    settings.SCITEX_WRITER_TEMPLATE_MIRROR_ENABLED = False

    # Act
    source = mirror.writer_template_source()

    # Assert
    assert source == {}


def test_a_ref_missing_upstream_fails_the_refresh_loudly(upstream, settings):
    # Arrange
    settings.SCITEX_WRITER_TEMPLATE_BRANCH = "no-such-branch"

    # Act
    try:
        mirror.refresh_mirror()
        message = "refreshed without the ref"
    except RuntimeError as exc:
        message = str(exc)

    # Assert
    assert "none of the refs ['no-such-branch']" in message


def test_full_template_takes_the_normal_path_without_a_recent_refresh(settings):
    # Arrange: no refresh has run (switched off, so none starts either).
    settings.SCITEX_WRITER_TEMPLATE_MIRROR_ENABLED = False

    # Act
    outcome = template_cache.clone_cached_template("research", "/nonexistent/x")

    # Assert
    assert outcome is None


def test_templates_outside_the_cache_take_the_normal_path(settings):
    # Arrange
    settings.SCITEX_WRITER_TEMPLATE_MIRROR_ENABLED = True

    # Act
    outcome = template_cache.clone_cached_template("app", "/nonexistent/x")

    # Assert
    assert outcome is None


# EOF
