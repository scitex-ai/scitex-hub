"""The page of a person's app is data to the Hub, and has no part in its session.

An app's ``index_partial.html`` is a file somebody wrote. It must not run in
the Hub's template engine, must not see the request, and must not become part
of a Hub page, where its scripts would act as the viewer. The markers here are
harmless: a sum, a name, a word.
"""

import base64
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import override_settings
from django.urls import reverse

from apps.workspace.apps_app.models import AppsModule, DevInstallation
from apps.workspace.apps_app.services import user_app_page

pytestmark = [pytest.mark.django_db, pytest.mark.security]

SHELL = {"HTTP_X_WORKSPACE_SHELL": "1"}
SCRIPT = "<script>window.owned_marker = 1</script>"
SUM = "sum[{% widthratio 7 1 6 %}]"
VIEWER = "viewer-name-marker"
ASKS_WHO = "who[{{ request.user.username }}]"


@pytest.fixture
def viewer():
    return get_user_model().objects.create_user(username=VIEWER)


@pytest.fixture
def base(tmp_path):
    with override_settings(
        BASE_DIR=tmp_path, USER_DATA_ROOT=str(tmp_path / "data" / "users")
    ):
        yield tmp_path


def _write(base, owner, repo, page, folder="templates"):
    path = base / "data" / "users" / owner / "proj" / repo / folder
    path.mkdir(parents=True)
    (path / "index_partial.html").write_text(page)
    return path.parent


def _private(base, viewer, page, owner=VIEWER, repo="myapp"):
    """An app installed for *viewer* alone; its module name."""
    _write(base, owner, repo, page)
    name = f"dev__{owner}__{repo}"
    DevInstallation.objects.create(
        user=viewer, source_owner=owner, source_repo=repo, module_name=name
    )
    return name


def _published(base, page):
    """An app everybody can open; its module name."""
    from apps.infra.project_app.models import Project
    from apps.infra.workspace_app.registry import ModuleConfig, register_module

    author = get_user_model().objects.create_user(username="author")
    project = Project.objects.create(owner=author, name="pub", slug="pub")
    AppsModule.objects.create(
        module_name="pub_marker_app",
        author=author,
        project=project,
        visibility="public",
        status="active",
    )
    _write(base, "author", "pub", page, folder="templates/pub_marker_app")
    register_module(
        ModuleConfig(
            name="pub_marker_app",
            label="Pub",
            app_name="apps_app",
            icon_fa="",
            partial_template="apps_app/user_apps/pub_marker_app_partial.html",
            context_builder="apps.workspace.apps_app.services.app_context.build_user_app_context",
            order=90,
        )
    )
    return "pub_marker_app"


@pytest.fixture
def forget_published():
    yield
    from apps.infra.workspace_app import registry

    registry._registry_by_name.pop("pub_marker_app", None)
    registry._registry[:] = [
        m for m in registry._registry if m.name != "pub_marker_app"
    ]


def _everything(client, name) -> str:
    """What the browser gets: the part in the Hub's page and the framed page."""
    part = client.get(
        reverse("workspace_app:module_content", args=[name]), **SHELL
    ).content.decode()
    frames = re.findall(r'src="([^"]+)"', part)
    return part + "".join(client.get(src).content.decode() for src in frames)


KINDS = {"private": _private, "published": _published}


def _app(kind, base, viewer, markup):
    return _private(base, viewer, markup) if kind == "private" else _published(base, markup)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("markup", "shown"), [(SUM, "sum[42]"), (ASKS_WHO, f"who[{VIEWER}]")]
)
def test_the_file_is_not_run_by_the_hub(
    kind, markup, shown, base, viewer, client, forget_published
):
    # Arrange
    client.force_login(viewer)
    name = _app(kind, base, viewer, markup)
    # Act
    html = _everything(client, name)
    # Assert
    assert shown not in html


@pytest.mark.parametrize("kind", KINDS)
def test_a_script_of_the_app_is_not_part_of_the_hubs_page(
    kind, base, viewer, client, forget_published
):
    # Arrange
    client.force_login(viewer)
    name = _app(kind, base, viewer, SCRIPT)
    # Act
    part = client.get(reverse("workspace_app:module_content", args=[name]), **SHELL)
    # Assert
    assert "owned_marker" not in part.content.decode()


def test_a_file_in_a_projects_static_folder_is_not_the_hubs(base):
    # Arrange
    folder = base / "data/users/someone/proj/private/static"
    folder.mkdir(parents=True)
    (folder / "owned-marker.html").write_text(SCRIPT)
    # Act
    found = finders.find("owned-marker.html")
    # Assert
    assert not found


# --- the framed markup -----------------------------------------------------------


def _frame_address(name):
    return reverse("workspace_app:user_app_page", args=[name])


def test_the_frame_shares_no_origin_with_the_hub(base, viewer, client):
    # Arrange
    client.force_login(viewer)
    name = _private(base, viewer, SCRIPT)
    # Act
    part = client.get(reverse("workspace_app:module_content", args=[name]), **SHELL)
    # Assert
    assert re.findall(r'sandbox="([^"]*)"', part.content.decode()) == ["allow-scripts"]


def test_the_page_is_sandboxed_also_when_opened_directly(base, viewer, client):
    # Arrange
    client.force_login(viewer)
    name = _private(base, viewer, SCRIPT)
    # Act
    policy = client.get(_frame_address(name))["Content-Security-Policy"].split("; ")
    # Assert
    assert {"sandbox allow-scripts", "default-src 'none'"} <= set(policy)


def test_the_page_is_shown_with_its_script(base, viewer, client):
    # Arrange
    client.force_login(viewer)
    name = _private(base, viewer, f"<h1>Mine</h1>{SCRIPT}")
    # Act
    html = client.get(_frame_address(name)).content.decode()
    # Assert
    assert html == f"<h1>Mine</h1>{SCRIPT}"


def test_another_person_sees_no_page_of_a_private_app(base, viewer, client):
    # Arrange
    name = _private(base, viewer, SCRIPT)
    client.force_login(get_user_model().objects.create_user(username="other"))
    # Act
    response = client.get(_frame_address(name))
    # Assert
    assert response.status_code == 404


def test_the_page_asks_for_a_login(base, viewer, client):
    # Arrange
    name = _private(base, viewer, SCRIPT)
    # Act
    response = client.get(_frame_address(name))
    # Assert
    assert response.status_code == 302


def test_the_program_of_somebody_elses_app_is_not_run(base, viewer, client):
    # Arrange: with a program and without a workspace, the author is told to
    # start one; anybody else sees the markup without values.
    client.force_login(viewer)
    name = _private(base, viewer, "v[{{ value }}]", owner="stranger")
    (base / "data/users/stranger/proj/myapp/views.py").write_text("raise SystemExit")
    # Act
    html = client.get(_frame_address(name)).content.decode()
    # Assert
    assert html == "v[]"


@pytest.mark.parametrize("linked", ["file", "folder"])
def test_a_page_is_read_through_no_link(linked, base, viewer, client):
    # Arrange
    client.force_login(viewer)
    name = _private(base, viewer, "x")
    project = base / "data/users" / VIEWER / "proj/myapp"
    elsewhere = project / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "index_partial.html").write_text("behind-a-link")
    if linked == "file":
        (project / "templates/index_partial.html").unlink()
        (project / "templates/index_partial.html").symlink_to(
            elsewhere / "index_partial.html"
        )
    else:
        (project / "templates/index_partial.html").unlink()
        (project / "templates").rmdir()
        (project / "templates").symlink_to(elsewhere)
    # Act
    html = client.get(_frame_address(name)).content.decode()
    # Assert
    assert "behind-a-link" not in html


def test_the_page_made_for_the_frame_comes_first(base, viewer, client):
    # Arrange
    client.force_login(viewer)
    name = _private(base, viewer, "{% load static %}a package's template")
    folder = base / "data/users" / VIEWER / "proj/myapp/templates"
    (folder / "frame.html").write_text("for-the-frame")
    # Act
    html = client.get(_frame_address(name)).content.decode()
    # Assert
    assert html == "for-the-frame"


# --- published: the approved file ----------------------------------------------


def test_a_published_page_does_not_come_from_the_authors_folder(
    base, viewer, client, forget_published
):
    # Arrange
    client.force_login(viewer)
    name = _published(base, "changed-after-approval")
    # Act
    html = client.get(_frame_address(name)).content.decode()
    # Assert
    assert "changed-after-approval" not in html


def test_a_new_submission_does_not_count_as_approved(base, forget_published):
    # Arrange: what submitting does, before anybody looked at it
    name = _published(base, "x")
    AppsModule.objects.filter(module_name=name).update(pinned_commit="a" * 40)
    # Act
    app = user_app_page.find_app(None, name)
    # Assert
    with pytest.raises(user_app_page.PageUnavailable):
        user_app_page.read_page(app)


APPROVED = "a" * 40


@pytest.fixture
def git_server(settings):
    """A real HTTP server in the place of the Hub's git server. ``answer`` is
    what it says about a file; it knows the approved commit only."""

    class Server(BaseHTTPRequestHandler):
        answer = {}

        def do_GET(self):
            path = "/api/v1/repos/author/pub/contents/templates/pub_marker_app/index_partial.html"
            known = self.path == f"{path}?ref={APPROVED}"
            self.send_response(200 if known else 404)
            self.end_headers()
            self.wfile.write(json.dumps(self.answer if known else {}).encode())

        def log_message(self, *_):
            pass

    http = HTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    settings.GITEA_URL = f"http://127.0.0.1:{http.server_port}"
    settings.GITEA_TOKEN = "x"
    yield Server
    http.shutdown()


def _file(text, kind="file"):
    content = base64.b64encode(text.encode()).decode()
    return {"type": kind, "size": len(text), "content": content}


@pytest.mark.parametrize(
    ("commit", "kind", "shown"),
    [(APPROVED, "file", True), ("b" * 40, "file", False), (APPROVED, "symlink", False)],
)
def test_a_published_page_is_the_approved_file(
    commit, kind, shown, base, viewer, client, git_server, forget_published
):
    # Arrange
    client.force_login(viewer)
    name = _published(base, "changed-after-approval")
    AppsModule.objects.filter(module_name=name).update(approved_commit=commit)
    git_server.answer = _file("<h1>approved-page</h1>", kind)
    # Act
    html = client.get(_frame_address(name)).content.decode()
    # Assert
    assert ("approved-page" in html) is shown


# --- values are text -------------------------------------------------------------


@pytest.mark.parametrize(
    ("markup", "values", "expected"),
    [
        ("{{ a }}", {"a": "<b>"}, "&lt;b&gt;"),
        ("{{a.b}} {{ a.c.1 }}", {"a": {"b": 1, "c": ["x", "y"]}}, "1 y"),
        ("{{ a }}", {"a": "{{ b }}", "b": "twice"}, "{{ b }}"),
        ("[{{ nothing }}][{{ a.b.c }}]", {"a": "text"}, "[][]"),
        ("{{ a.upper }}{{ a.__class__ }}", {"a": "text"}, ""),
        ("{{ a.append }}{{ a.99 }}", {"a": [1]}, ""),
        ("{{ a|upper }}", {"a": "text"}, "{{ a|upper }}"),
        ("{{ a }}", {"a": True}, "true"),
    ],
)
def test_a_value_is_put_in_as_text_and_nothing_is_run(markup, values, expected):
    # Arrange
    text = markup
    # Act
    html = user_app_page.fill(text, values)
    # Assert
    assert html == expected
