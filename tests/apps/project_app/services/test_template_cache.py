"""The "Full" project template is served from the Hub's own copy, when it has one."""

import json
import time

import pytest

from apps.infra.project_app.services import template_cache


@pytest.fixture(name="folder")
def _folder(settings, tmp_path):
    settings.SCITEX_HUB_TEMPLATE_CACHE_DIR = str(tmp_path)
    settings.SCITEX_HUB_TEMPLATE_CACHE_ENABLED = True
    settings.SCITEX_HUB_TEMPLATE_CACHE_REFRESH_SECONDS = 10**9
    settings.SCITEX_HUB_TEMPLATE_CACHE_MAX_AGE_SECONDS = 60
    return tmp_path


def _refreshed(seconds_ago):
    template_cache._stamp_path().write_text(
        json.dumps({"fetched_at": time.time() - seconds_ago})
    )


def test_switched_off_the_template_takes_the_normal_path(folder, settings):
    # Arrange
    settings.SCITEX_HUB_TEMPLATE_CACHE_ENABLED = False
    # Act
    outcome = template_cache.clone_cached_template("research", folder / "x")
    # Assert
    assert outcome is None


def test_templates_outside_the_cache_take_the_normal_path(folder):
    # Arrange
    _refreshed(0)
    # Act
    outcome = template_cache.clone_cached_template("app", folder / "x")
    # Assert
    assert outcome is None


def test_a_copy_past_its_maximum_age_is_not_used(folder):
    # Arrange
    _refreshed(120)
    # Act
    outcome = template_cache.clone_cached_template("research", folder / "x")
    # Assert
    assert outcome is None


def test_the_state_of_the_cache_is_kept_in_its_own_folder(folder):
    # Arrange
    _refreshed(0)
    # Act
    kept = template_cache._stamp_path().parent
    # Assert
    assert kept == folder
