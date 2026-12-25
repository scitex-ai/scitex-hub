"""AI Setup > Skills lists the skills installed packages really ship, fast.

Card hub-ux-ai-setup-slow-empty-20261204: /ai-setup/skills/ took 22 s and
then read "No skills available." The pane shelled out to
``python -m scitex skills list``, which exits non-zero with empty stdout as
soon as one skill namespace is declared by two installed distributions.

These tests run real discovery against the packages installed in this
environment (no mocks): discovery finds skills, the second read is a cache
hit, a full page never waits on a cold discovery, and the item detail reads
a skill's markdown without leaving its tree.
"""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.infra.accounts_app.services import ai_setup_skills

URL = "/ai-setup/skills/"
PARTIAL = {"HTTP_X_WORKSPACE_SHELL": "1"}


@pytest.fixture
def cold_cache():
    ai_setup_skills.clear_cache()
    yield
    ai_setup_skills.clear_cache()


@pytest.fixture
def client_logged_in(db):
    user = User.objects.create_user("aisetup", "aisetup@example.com", "pw-aisetup-1")
    client = Client()
    client.force_login(user)
    return client


def test_discovery_against_installed_packages_finds_skills(cold_cache):
    # Arrange -- figrecipe is a hub dependency and ships a skill tree.
    # Act
    names = {item["name"] for item in ai_setup_skills.get_skill_items()}
    # Assert
    assert "figrecipe" in names, sorted(names)[:20]


def test_second_read_is_served_from_the_version_keyed_cache(cold_cache):
    # Arrange
    first = ai_setup_skills.get_skill_items()
    # Act
    second = ai_setup_skills.get_skill_items()
    # Assert
    assert (second is first, ai_setup_skills.cached_skill_items() is first) == (
        True,
        True,
    )


def test_cold_full_page_renders_without_running_discovery(cold_cache, client_logged_in):
    # Arrange
    # Act
    response = client_logged_in.get(URL)
    html = response.content.decode()
    # Assert
    assert (
        response.status_code,
        f'data-ai-setup-deferred="{URL}"' in html,
        ai_setup_skills.cached_skill_items(),
    ) == (200, True, None)


def test_partial_request_lists_installed_skills(cold_cache, client_logged_in):
    # Arrange
    # Act
    response = client_logged_in.get(URL, **PARTIAL)
    html = response.content.decode()
    # Assert
    assert (
        response.status_code,
        'data-item-name="figrecipe"' in html,
        "No skills available" in html,
    ) == (200, True, False)


def test_warm_full_page_renders_items_inline(cold_cache, client_logged_in):
    # Arrange
    ai_setup_skills.get_skill_items()
    # Act
    html = client_logged_in.get(URL).content.decode()
    # Assert
    assert (
        'data-item-name="figrecipe"' in html,
        "data-ai-setup-deferred" in html,
    ) == (True, False)


def test_item_detail_returns_the_skill_markdown(cold_cache, client_logged_in):
    # Arrange
    # Act
    payload = client_logged_in.get("/ai-setup/api/item/skills/figrecipe/").json()
    # Assert
    assert "figrecipe" in payload["content"]


def test_skill_reader_never_reads_outside_the_skill_tree(cold_cache, tmp_path):
    # Arrange -- a real markdown file outside figrecipe's skill tree, named
    # by a leaf that climbs out of the tree with "..".
    import os

    ai_setup_skills.get_skill_items()
    tree, _ = ai_setup_skills._load().roots["figrecipe"]
    (tmp_path / "outside.md").write_text("# secret\n")
    climbing = "figrecipe:" + os.path.relpath(tmp_path / "outside", tree)
    # Act
    content = ai_setup_skills.read_skill(climbing)
    # Assert
    assert content == ""


# ---- the page needs no account: it shows what /docs/skills/ shows


def _public_names():
    """What /docs/skills/ shows, in the words of this page."""
    from apps.infra.public_app.services import skill_library

    return {
        page["namespace"]
        if page["name"] == "SKILL"
        else f"{page['namespace']}:{page['name']}"
        for row in skill_library.public_packages()
        for page in skill_library.installed_skill_guides(row["name"])["entries"]
    }


def test_the_page_lists_no_text_that_the_docs_hide(cold_cache):
    # Arrange
    shown = _public_names()
    # Act
    listed = {item["name"] for item in ai_setup_skills.get_skill_items()}
    # Assert
    assert listed - shown == set()


def test_a_hidden_text_cannot_be_read_by_its_name(cold_cache, client, db, settings):
    # Arrange
    settings.HIDDEN_SKILL_PAGES = ("figrecipe/01_installation", "figrecipe/SKILL")
    leaves = [i["name"] for i in ai_setup_skills.get_skill_items()]
    # Act
    said = [
        client.get(f"/ai-setup/api/item/skills/{name}/").json()["content"]
        for name in ("figrecipe", "figrecipe:SKILL", "figrecipe:01_installation")
    ]
    # Assert
    assert (said, any(n.startswith("figrecipe:") for n in leaves)) == ([""] * 3, True)


def test_a_text_with_a_mark_is_not_listed(cold_cache, settings):
    # Arrange
    settings.HIDDEN_SKILL_MARKS = (r"(?i)figrecipe",)
    # Act
    names = {item["name"] for item in ai_setup_skills.get_skill_items()}
    # Assert
    assert "figrecipe" not in names


def test_the_skills_of_a_package_that_is_not_public_stay_unseen(
    cold_cache, client, db, settings
):
    # Arrange
    settings.PUBLIC_SKILL_PACKAGES = ()
    # Act
    html = client.get(URL, **PARTIAL).content.decode()
    said = client.get("/ai-setup/api/item/skills/figrecipe/").json()["content"]
    # Assert
    assert ('data-item-name="' in html, said) == (False, "")


# EOF
