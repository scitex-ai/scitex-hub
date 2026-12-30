"""Opening a page of a project one works in makes it the current project.

A mailed link opened a file of one project, and the next page was about another
one, chosen earlier. The rule is in one place
(``project_app/middleware_opened_project.py``) and holds for a page a person
opens, never for what an open tab asks in the background.
"""

import sys
from pathlib import Path

import pytest
from django.contrib.auth.models import User

from apps.infra.organizations_app.models import Organization
from apps.infra.project_app.models import Project
from apps.infra.project_app.services.filesystem.paths import get_user_base_path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_files_in_and_out import Place  # noqa: E402

#: What a browser sends when a person opens a page.
OPENED = {
    "HTTP_ACCEPT": "text/html,application/xhtml+xml,*/*;q=0.8",
    "HTTP_SEC_FETCH_DEST": "document",
    "HTTP_SEC_FETCH_MODE": "navigate",
}
#: The same after static/shared/sw.js handed the request on (measured in Chrome).
THROUGH_THE_WORKER = {**OPENED, "HTTP_SEC_FETCH_DEST": "empty"}


@pytest.fixture
def linked(db):
    """The project of the mailed link."""
    place = Place()
    yield place
    place.end()


def _with_a_project_chosen(client):
    """The person's own project, chosen before the link was opened."""
    user = User.objects.get(pk=client.session["_auth_user_id"])
    root = get_user_base_path(user) / "chosen"
    root.mkdir(parents=True, exist_ok=True)
    (root / "README.md").write_text("# chosen\n")
    Project.objects.bulk_create([Project(name="chosen", slug="chosen", owner=user)])
    profile = user.profile
    profile.last_active_repository = Project.objects.get(owner=user, slug="chosen")
    profile.save(update_fields=["last_active_repository"])
    return client


def _current(client) -> str:
    user = User.objects.get(pk=client.session["_auth_user_id"])
    return user.profile.last_active_repository.slug


PAGES = [
    "/{owner}/p/",
    "/{owner}/p/?view=repository",
    "/{owner}/p/blob/data/sample.csv",
    "/{owner}/p/tree/main/data",
    "/{owner}/p/data/",
    "/{owner}/p/commits/main/README.md",
    "/{owner}/p/issues/",
    "/{owner}/p/review/",
    "/apps/writer/?project={owner}/p",
    "/apps/live-paper/?project={owner}/p",
    "/apps/scholar/?project={owner}/p",
]


@pytest.mark.parametrize("who", ["owner", "member"])
@pytest.mark.parametrize("address", PAGES)
def test_every_page_of_a_project_makes_it_the_current_one(linked, address, who):
    # Arrange
    browser = _with_a_project_chosen(linked.person(who))
    # Act
    browser.get(address.format(owner=linked.owner.username), **OPENED)
    # Assert
    assert _current(browser) == "p"


@pytest.mark.parametrize("address", ["settings/", "settings/collaboration/"])
def test_the_pages_for_sharing_make_it_the_current_one(linked, address):
    # Arrange
    browser = _with_a_project_chosen(linked.person("owner"))
    # Act
    browser.get(f"/{linked.owner.username}/p/{address}", **OPENED)
    # Assert
    assert _current(browser) == "p"


@pytest.mark.parametrize("after", ["/", "/chat/", "/apps/scholar/", "/new/"])
def test_the_next_page_names_the_project_of_the_link(linked, after):
    # Arrange
    browser = _with_a_project_chosen(linked.person("member"))
    browser.get(f"/{linked.owner.username}/p/blob/README.md", **OPENED)
    # Act
    answer = browser.get(after, **OPENED).content.decode()
    # Assert
    assert f"{linked.owner.username}/p" in answer


def test_a_page_through_the_site_s_service_worker_counts(linked):
    # Arrange
    browser = _with_a_project_chosen(linked.person("member"))
    # Act
    browser.get(f"/{linked.owner.username}/p/issues/", **THROUGH_THE_WORKER)
    # Assert
    assert _current(browser) == "p"


def test_the_page_asked_for_before_signing_in_counts(linked):
    # Arrange
    browser = _with_a_project_chosen(linked.person("member"))
    # Act
    browser.get(
        f"/{linked.owner.username}/p/issues/",
        HTTP_CACHE_CONTROL="max-age=0",
        HTTP_REFERER="http://testserver/auth/login/?next=/a/p/issues/",
        **OPENED,
    )
    # Assert
    assert _current(browser) == "p"


def test_the_project_of_an_organisation_counts(linked):
    # Arrange
    browser = _with_a_project_chosen(linked.person("owner"))
    lab = Organization.objects.create(name="Lab", slug="lab-of-leaves")
    Project.objects.filter(pk=linked.project.pk).update(org_owner=lab)
    # Act
    browser.get("/lab-of-leaves/p/issues/", **OPENED)
    # Assert
    assert _current(browser) == "p"


BACKGROUND = {
    "asked by a script": {"HTTP_ACCEPT": "*/*", "HTTP_SEC_FETCH_MODE": "cors"},
    "a part of a page": {**OPENED, "HTTP_X_REQUESTED_WITH": "XMLHttpRequest"},
    "a script that wants HTML": {**OPENED, "HTTP_SEC_FETCH_MODE": "same-origin"},
    "in a frame": {**OPENED, "HTTP_SEC_FETCH_DEST": "iframe"},
    "fetched ahead": {**OPENED, "HTTP_SEC_PURPOSE": "prefetch;prerender"},
    "loaded again": {**OPENED, "HTTP_CACHE_CONTROL": "max-age=0"},
    "a program": {"HTTP_ACCEPT": "*/*"},
}


@pytest.mark.parametrize(
    "address", ["/{owner}/p/issues/", "/apps/writer/?project={owner}/p"]
)
@pytest.mark.parametrize("how", sorted(BACKGROUND))
def test_what_nobody_opened_changes_nothing(linked, how, address):
    # Arrange
    browser = _with_a_project_chosen(linked.person("owner"))
    # Act
    browser.get(address.format(owner=linked.owner.username), **BACKGROUND[how])
    # Assert
    assert _current(browser) == "chosen"


@pytest.mark.parametrize("method", ["head", "post"])
def test_only_a_page_that_is_read_counts(linked, method):
    # Arrange
    browser = _with_a_project_chosen(linked.person("owner"))
    # Act
    getattr(browser, method)(f"/{linked.owner.username}/p/issues/", **OPENED)
    # Assert
    assert _current(browser) == "chosen"


@pytest.mark.parametrize(
    "address", ["/{owner}/p/archive.zip", "/{owner}/p/blob/README.md?mode=raw"]
)
def test_a_file_that_is_fetched_changes_nothing(linked, address):
    # Arrange
    browser = _with_a_project_chosen(linked.person("owner"))
    # Act
    browser.get(address.format(owner=linked.owner.username), **OPENED)
    # Assert
    assert _current(browser) == "chosen"


def test_a_second_open_tab_does_not_change_the_project_back(linked):
    """One tab shows p and asks the server; the person went on in the other."""
    # Arrange
    browser = _with_a_project_chosen(linked.person("owner"))
    me = linked.owner.username
    browser.get(f"/{me}/p/", **OPENED)
    browser.get(f"/{me}/chosen/", **OPENED)
    background = BACKGROUND["asked by a script"]
    # Act
    for address in ("api/git/status/", "api/file-tree/", "?tab=files") * 3:
        browser.get(f"/{me}/p/{address}", **background)
        browser.get(f"/{me}/chosen/{address}", **background)
        browser.head(f"/apps/writer/?project={me}/p", **OPENED)
        browser.get(f"/{me}/p/{address}", **background)
    # Assert
    assert _current(browser) == "chosen"


def test_a_public_project_one_visits_does_not_become_the_current_one(db):
    # Arrange
    place = Place("public")
    browser = _with_a_project_chosen(place.person("stranger"))
    # Act
    browser.get(f"/{place.owner.username}/p/", **OPENED)
    place.end()
    # Assert
    assert _current(browser) == "chosen"


def test_a_page_without_a_project_stores_no_default(linked):
    # Arrange
    browser = linked.person("owner")
    # Act
    browser.get("/", **OPENED)
    # Assert
    owner = User.objects.get(pk=linked.owner.pk)
    assert owner.profile.last_active_repository_id is None


def test_an_app_without_a_project_answers_a_person_with_a_page(linked):
    """Through the service worker the browser looked like a program, and got JSON."""
    # Arrange
    browser = linked.person("owner")
    # Act
    answer = browser.get("/apps/writer/?project=nobody/none", **THROUGH_THE_WORKER)
    # Assert
    assert answer["Content-Type"].startswith("text/html")


def test_the_chat_beside_an_app_names_the_current_project(linked):
    # Arrange
    browser = _with_a_project_chosen(linked.person("member"))
    browser.get(f"/{linked.owner.username}/p/", **OPENED)
    # Act
    answer = browser.get("/apps/scholar/", **OPENED).content.decode()
    # Assert
    assert f'data-active-project-key="{linked.owner.username}/p"' in answer


def test_the_chat_s_own_page_names_the_current_project(linked):
    # Arrange
    browser = _with_a_project_chosen(linked.person("member"))
    browser.get(f"/{linked.owner.username}/p/", **OPENED)
    # Act
    answer = browser.get("/chat/", **OPENED).content.decode()
    # Assert
    assert f'data-chat-scope="{linked.owner.username}/p"' in answer
