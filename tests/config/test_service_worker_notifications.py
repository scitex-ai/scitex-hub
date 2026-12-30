"""Execute the actual worker: it shows notifications and opens our pages only."""

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SITE = "https://owned.invalid"
REVIEW = f"{SITE}/security/keeper/review/"


@pytest.fixture(scope="module")
def worker():
    fixture = Path(__file__).with_name("fixtures") / "worker_notifications.cjs"
    run = subprocess.run(
        ["node", str(fixture), str(ROOT / "static/shared/sw.js")],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_a_push_shows_its_text_and_page(worker):
    # Arrange
    names = ("title", "body", "tag", "renotify", "data")
    # Act
    shown = {name: worker["shown"][name] for name in names}
    # Assert
    assert shown == {
        "title": "SciTeX",
        "body": "waits",
        "tag": "keeper",
        "renotify": True,
        "data": {"url": REVIEW},
    }


@pytest.mark.parametrize("case", ["without_data", "with_broken_data"])
def test_a_push_nobody_can_read_still_shows_something(worker, case):
    # Arrange
    shown = worker[case]
    # Act
    seen = (shown["title"], shown["data"]["url"])
    # Assert
    assert seen == ("SciTeX", f"{SITE}/")


def test_a_notification_never_leads_to_another_site(worker):
    # Arrange
    # Act
    targets = worker["foreign_targets"]
    # Assert
    assert targets == [f"{SITE}/"] * 5


def test_a_tap_opens_the_page(worker):
    # Arrange
    # Act
    result = worker["click_without_window"]
    # Assert
    assert result == {"opened": [REVIEW], "closed": True, "windows": [[]]}


def test_a_tap_uses_the_window_that_shows_the_page_and_loads_it_again(worker):
    # Arrange
    # Act
    result = worker["click_with_window"]
    # Assert
    assert result == {
        "opened": [],
        "closed": True,
        "windows": [[], ["focus", REVIEW]],
    }


def test_a_tap_uses_a_window_the_worker_does_not_control(worker):
    # Arrange
    # Act
    result = worker["click_with_uncontrolled_window"]
    # Assert
    assert (result["opened"], result["windows"]) == ([], [["focus"]])


def test_a_window_of_another_site_is_left_alone(worker):
    # Arrange
    # Act
    result = worker["click_with_foreign_window"]
    # Assert
    assert (result["opened"], result["windows"]) == ([REVIEW], [[]])


def test_notifications_are_never_cached(worker):
    # Arrange
    # Act
    calls = worker["cache_calls"]
    # Assert
    assert calls == []


def test_the_home_screen_app_opens_by_itself_as_ios_demands():
    # Arrange
    manifest = json.loads((ROOT / "static/shared/manifest.json").read_text())
    # Act
    display = manifest["display"]
    # Assert
    assert display == "standalone"
