"""Exercise the scheduled GitHub refresh without contacting GitHub or Redis."""

from unittest.mock import patch

from django.conf import settings
from django.core.cache.backends.locmem import LocMemCache

from apps.infra.public_app.services import landing_github_live as live
from apps.infra.public_app.tasks import refresh_landing_github_counts
from apps.infra.public_app.templatetags.landing_i18n import landing_github_repositories


def test_beat_warms_the_same_cache_used_by_the_page_and_endpoint():
    entry = settings.CELERY_BEAT_SCHEDULE["refresh-landing-github-counts"]
    assert entry["task"] == refresh_landing_github_counts.name
    assert entry["options"]["expire_seconds"] < entry["schedule"] <= live.CACHE_SECONDS
    backend = LocMemCache("landing-worker", {})
    backend.clear()
    result = live.bootstrap_counts()
    result.update(status="fresh", fetched_at="2099-01-01T00:00:00+00:00")
    result["repositories"]["scitex-python"].update(stars=1234, forks=567)
    with (
        patch.object(live, "counts_cache", return_value=backend) as cache,
        patch.object(live, "fetch_official_counts", return_value=result) as fetch,
    ):
        refresh_landing_github_counts.run()
        cache.assert_called_once_with(shared=True)
        refresh_landing_github_counts.run()
        cards = landing_github_repositories()
        assert live.cached_counts(backend) == result
        fetch.assert_called_once_with()
    card = cards["groups"][0]["cards"][0]
    assert (card["stars"], card["forks"]) == (1234, 567)
    assert cards["checked_ms"] == 4070908800000


def test_invalid_or_older_cache_keeps_snapshot():
    backend = LocMemCache("landing-render", {})
    expected = live.landing_cards(None)
    old = live.bootstrap_counts()
    old.update(status="fresh", fetched_at="2000-01-01T00:00:00+00:00")
    old["repositories"]["scitex-python"]["stars"] = 9999
    backend.set(live.LAST_GOOD_KEY, old)
    assert live.landing_cards(backend) == expected
    old["fetched_at"] = "2099-01-01T00:00:00+00:00"
    old["repositories"]["scitex-python"]["stars"] = -1
    backend.set(live.LAST_GOOD_KEY, old)
    assert live.landing_cards(backend) == expected


def test_no_background_fetch_with_process_local_cache(settings):
    settings.CACHES = {
        "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
    }
    with patch.object(live, "cached_counts") as refresh:
        refresh_landing_github_counts.run()
        refresh.assert_not_called()
