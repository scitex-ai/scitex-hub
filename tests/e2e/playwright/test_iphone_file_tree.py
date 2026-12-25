#!/usr/bin/env python3
"""On an iPhone, a file inside a folder can be found and opened from the tree.

Report (2026-12-13, dev and prod): on iPhone-sized screens a file inside a
folder never appeared in the project file tree, so it could not be opened.
Cause: the shared shell CSS (sidebar, viewer, file tree, mobile layout) only
came in with the AI-chat bundle, which a guest does not load. The guest's tree
rendered unstyled -- no indentation, toggle buttons the size of the row -- so
a tap meant for the nested file landed on the folder and collapsed it again.

Both roles are checked: the owner (who always had the CSS) and the guest.
Fixtures: tests/e2e/playwright/guest_fixture.py.
"""

from __future__ import annotations

import pytest

from tests.e2e.playwright.guest_fixture import make_guest_world, sign_in

pytestmark = pytest.mark.e2e

TREE = "#ws-worktree-tree"


@pytest.fixture(scope="module")
def world():
    return make_guest_world("accepted")


def _open_project(page, base_url, world, role):
    user = world.owner if role == "owner" else world.guest
    sign_in(page, base_url, user, world.password)
    page.goto(base_url + world.project_path)
    folder = page.locator(f"{TREE} .wft-name", has_text="notes").first
    folder.wait_for(state="visible")
    return folder


@pytest.mark.parametrize("role", ["owner", "guest"])
def test_tapping_a_folder_shows_the_file_inside_it_on_an_iphone(
    mobile_page, pw_base_url, world, role
):
    # Arrange
    folder = _open_project(mobile_page, pw_base_url, world, role)
    # Act
    folder.tap()
    nested = mobile_page.locator(f"{TREE} .wft-name", has_text="results.md").first
    nested.wait_for(state="visible")
    # Assert: drawn inside the folder (indented), not as a sibling of it.
    # Measured in one tick in the page: the tree re-renders once after load.
    indent = mobile_page.wait_for_function(
        """() => {
          const names = [...document.querySelectorAll('#ws-worktree-tree .wft-name')];
          const x = (t) => {
            const el = names.find((n) => n.textContent.trim() === t);
            return el && el.offsetParent ? el.getBoundingClientRect().left : null;
          };
          const d = x('results.md') - x('notes');
          return x('notes') !== null && x('results.md') !== null && d > 4 ? d : null;
        }"""
    ).json_value()
    assert indent > 4


@pytest.mark.parametrize("role", ["owner", "guest"])
def test_tapping_the_nested_file_opens_it_on_an_iphone(
    mobile_page, pw_base_url, world, role
):
    # Arrange
    folder = _open_project(mobile_page, pw_base_url, world, role)
    folder.tap()
    nested = mobile_page.locator(f"{TREE} .wft-name", has_text="results.md").first
    nested.wait_for(state="visible")
    # Act
    nested.tap()
    # Assert: the file's text is shown and the folder stayed open
    mobile_page.wait_for_function(
        "() => document.body.innerText.includes('Accuracy 0.93 on the held-out set.')"
    )
    assert nested.is_visible()


def test_a_quick_tap_on_a_folder_then_its_file_still_opens_the_file(
    mobile_page, pw_base_url, world
):
    # Arrange: two quick taps (folder, then the file inside) reach the page
    # as one double click -- the file's click carries detail=2
    folder = _open_project(mobile_page, pw_base_url, world, "guest")
    folder.tap()
    nested = mobile_page.locator(f"{TREE} .wft-name", has_text="results.md").first
    nested.wait_for(state="visible")
    # Act
    nested.dispatch_event("click", {"detail": 2, "button": 0, "bubbles": True})
    # Assert
    mobile_page.wait_for_function(
        "() => document.body.innerText.includes('Accuracy 0.93 on the held-out set.')"
    )
    assert "Accuracy 0.93" in mobile_page.locator("body").inner_text()


def test_a_folder_tap_toggles_once_when_a_focus_folder_is_remembered(
    mobile_page, pw_base_url, world
):
    # Arrange: a remembered focus folder made the tree bind its tap handler
    # twice, so every tap toggled twice and a folder never changed state
    key = f"scitex_workspace_tree_{world.owner}_{world.slug}_hub"
    mobile_page.context.add_init_script(
        f"localStorage.setItem({key!r}, JSON.stringify("
        "{focusPathPerMode: {hub: 'notes'}}))"
    )
    folder = _open_project(mobile_page, pw_base_url, world, "guest")
    nested = mobile_page.locator(f"{TREE} .wft-name", has_text="results.md").first
    nested.wait_for(state="visible")
    # Act
    folder.tap()
    # Assert: the remembered-open folder closed
    nested.wait_for(state="hidden")
    assert not nested.is_visible()
