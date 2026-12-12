#!/usr/bin/env python3
"""Guest access in a real browser: the failures a dev walk found (2026-12-12).

Each test replays one walk finding against the served app (baked frontend,
real database rows, real files on disk); the unit tests had passed for all of
them. Fixtures: tests/e2e/playwright/guest_fixture.py.
"""

from __future__ import annotations

import io
import zipfile

import pytest

from tests.e2e.playwright.guest_fixture import make_guest_world, sign_in

pytestmark = pytest.mark.e2e


@pytest.fixture
def accepted_world():
    return make_guest_world("accepted")


@pytest.fixture
def guest_on_project(desktop_page, pw_base_url, accepted_world):
    """The viewer guest, signed in, on the shared project's page."""
    refused = []
    desktop_page.on(
        "response",
        lambda response: (
            refused.append(f"{response.status} {response.url}")
            if response.url.startswith(pw_base_url) and response.status in (401, 403)
            else None
        ),
    )
    sign_in(desktop_page, pw_base_url, accepted_world.guest, accepted_world.password)
    desktop_page.goto(pw_base_url + accepted_world.project_path)
    desktop_page.locator(
        "[data-project-tree-public] #ws-worktree-tree .wft-name", has_text="notes"
    ).first.wait_for(state="visible")
    return desktop_page, accepted_world, refused


def test_a_guest_accepts_an_invite_by_clicking_accept(desktop_page, pw_base_url):
    # Arrange: dev walk item 1 -- the POST was refused "Origin checking failed - null"
    world = make_guest_world("pending")
    sign_in(desktop_page, pw_base_url, world.guest, world.password)
    desktop_page.goto(f"{pw_base_url}/invitations/guest/{world.invite_token}/")
    # Act
    with desktop_page.expect_navigation():
        desktop_page.locator('[data-guest-action="accept"]').click()
    # Assert
    assert desktop_page.url.rstrip("/").endswith(world.project_path.rstrip("/")) or (
        world.project_path in desktop_page.url
    ), desktop_page.url


def test_a_guest_sees_the_nested_files_of_the_shared_project(guest_on_project):
    # Arrange: dev walk item 2 -- the tree showed only the project name
    page, _, _ = guest_on_project
    tree = page.locator("[data-project-tree-public] #ws-worktree-tree")
    tree.locator(".wft-name", has_text="notes").first.click()
    nested = tree.locator(".wft-name", has_text="results.md").first
    # Act
    nested.wait_for(state="visible")
    # Assert
    assert nested.is_visible()


def test_a_guest_opens_a_file_in_the_viewer(guest_on_project):
    # Arrange: dev walk item 2 -- the viewer stayed on "No file selected"
    page, _, _ = guest_on_project
    tree = page.locator("[data-project-tree-public] #ws-worktree-tree")
    tree.locator(".wft-name", has_text="notes").first.click()
    tree.locator(".wft-name", has_text="results.md").first.click()
    viewer = page.locator("[data-project-tree-public] .editor-split-right")
    # Act: the rendered text, as a reader sees it (innerText skips hidden copies)
    page.wait_for_function(
        "el => el.innerText.includes('Accuracy 0.93 on the held-out set.')",
        arg=viewer.element_handle(),
    )
    # Assert
    assert "Accuracy 0.93 on the held-out set." in viewer.inner_text()


def test_a_guest_downloads_a_single_file(guest_on_project, pw_base_url):
    # Arrange
    page, world, _ = guest_on_project
    url = (
        f"{pw_base_url}/api/workspace/file-content/notes/results.md"
        f"?project_id={world.project_id}&raw=true&download=true"
    )
    # Act
    response = page.request.get(url)
    # Assert
    assert "Accuracy 0.93" in response.text(), response.status


def test_a_guest_downloads_the_whole_project(guest_on_project, pw_base_url):
    # Arrange
    page, world, _ = guest_on_project
    # Act
    response = page.request.get(f"{pw_base_url}{world.project_path}archive.zip")
    # Assert
    assert any(
        name.endswith("notes/results.md")
        for name in zipfile.ZipFile(io.BytesIO(response.body())).namelist()
    )


def test_the_guest_page_makes_no_refused_background_calls(guest_on_project):
    # Arrange: dev walk item 3 -- console jobs, LLM and prefs calls answered 403
    page, _, refused = guest_on_project
    # Act
    page.wait_for_timeout(3_000)
    # Assert
    assert refused == []


def test_the_pane_says_the_project_is_shared_with_the_guest(guest_on_project):
    # Arrange: dev walk item 4 -- it said "Public Projects" for a private project
    page, _, _ = guest_on_project
    # Act
    label = page.locator('[data-project-tree-label="shared"]').first
    # Assert
    assert label.is_visible()


@pytest.mark.parametrize("viewport", ["iphone"])
def test_owner_guest_settings_fit_an_iphone(
    mobile_page, pw_base_url, accepted_world, viewport
):
    # Arrange: dev walk item 5 -- the menu took the full width, the panel was cut off
    sign_in(mobile_page, pw_base_url, accepted_world.owner, accepted_world.password)
    mobile_page.goto(f"{pw_base_url}{accepted_world.project_path}settings/")
    mobile_page.locator('.settings-nav-item[data-section="guests"]').click()
    panel = mobile_page.locator("#guests")
    panel.wait_for(state="visible")
    # Act
    box = panel.bounding_box()
    width = mobile_page.viewport_size["width"]
    # Assert
    assert box["x"] >= 0 and box["x"] + box["width"] <= width + 1, (box, width)


def test_revoke_buttons_name_what_they_end(desktop_page, pw_base_url, accepted_world):
    # Arrange: dev walk item 6 -- an active guest and a pending link had
    # look-alike rows with look-alike "Revoke" buttons
    sign_in(desktop_page, pw_base_url, accepted_world.owner, accepted_world.password)
    desktop_page.goto(f"{pw_base_url}{accepted_world.project_path}settings/")
    desktop_page.locator('.settings-nav-item[data-section="guests"]').click()
    remove = desktop_page.locator(
        f'[data-guest-remove-access="{accepted_world.guest}"]'
    )
    # Act
    with desktop_page.expect_navigation():
        remove.click()
    desktop_page.locator('.settings-nav-item[data-section="guests"]').click()
    # Assert: the person is gone, the pending link is still offered for cancelling
    assert (
        desktop_page.locator(
            f'[data-guest-remove-access="{accepted_world.guest}"]'
        ).count(),
        desktop_page.locator(
            '[data-guest-list="pending"] [data-guest-cancel-invite]'
        ).count(),
    ) == (0, 1)
