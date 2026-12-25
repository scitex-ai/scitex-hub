"""Resolve actual leaf bundle directories through the actual user jail."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from django.conf import settings
from django.test import RequestFactory, override_settings
from scitex_live_paper import BundleAccessDenied, BundleNotFound
from scitex_sdk.ui.project_scope import LocalProjectProvider

from apps.workspace.live_paper_app.mount import hub_resolver


class FixtureProjectProvider(LocalProjectProvider):
    """Real file-backed provider through the host's public dotted-path SPI."""

    def __init__(self):
        super().__init__(
            Path(settings.BASE_DIR) / "data/users/bundle-reader/proj",
            state_file=Path(settings.BASE_DIR) / "project-preference.json",
        )


def _request(path):
    request = RequestFactory().get("/apps/live-paper/", {"working_dir": str(path)})
    request.user = SimpleNamespace(username="bundle-reader", is_authenticated=False)
    return request


def _bundle(root):
    root.mkdir(parents=True)
    (root / "manuscript.tex").write_text(
        r"\documentclass{article}\begin{document}Example\end{document}"
    )
    (root / "claims.json").write_text("[]")
    return root


def test_directory_bundle_loads_through_real_leaf_parser(tmp_path):
    bundle = _bundle(tmp_path / "data/users/bundle-reader/proj/demo/paper")
    with override_settings(BASE_DIR=tmp_path):
        context = hub_resolver(_request(bundle))
        loaded = context.source.load()
    assert (
        loaded.root,
        loaded.manuscript_path.name,
        loaded.claims,
        context.api_base,
    ) == (
        bundle,
        "manuscript.tex",
        [],
        "/apps/live-paper/api/",
    )


def test_file_is_not_a_bundle_directory(tmp_path):
    bundle = _bundle(tmp_path / "data/users/bundle-reader/proj/demo/paper")
    with override_settings(BASE_DIR=tmp_path), pytest.raises(BundleNotFound):
        hub_resolver(_request(bundle / "claims.json"))


def test_another_users_directory_remains_forbidden(tmp_path):
    bundle = _bundle(tmp_path / "data/users/somebody-else/proj/demo/paper")
    with override_settings(BASE_DIR=tmp_path), pytest.raises(BundleAccessDenied):
        hub_resolver(_request(bundle))


def test_nested_bundle_symlink_cannot_read_another_users_claims(tmp_path):
    bundle = _bundle(tmp_path / "data/users/bundle-reader/proj/demo/paper")
    foreign = _bundle(tmp_path / "data/users/somebody-else/proj/demo/paper")
    (bundle / "claims.json").unlink()
    (bundle / "claims.json").symlink_to(foreign / "claims.json")
    with override_settings(BASE_DIR=tmp_path), pytest.raises(BundleAccessDenied):
        hub_resolver(_request(bundle)).source.load()


@pytest.mark.parametrize("embedded", [False, True])
def test_full_app_keeps_header_and_explicit_iframe_can_hide_it(tmp_path, embedded):
    from scitex_live_paper._django.views import viewer_page

    bundle = _bundle(tmp_path / "data/users/bundle-reader/proj/demo/paper")
    request = _request(bundle)
    if embedded:
        request.GET = request.GET.copy()
        request.GET["embed"] = "1"
    with override_settings(BASE_DIR=tmp_path, DEBUG=True, VITE_USE_BUILD=False):
        request.live_paper_context = hub_resolver(request)
        response = viewer_page(request)
    assert (b'data-embed-mode="1"' in response.content) == embedded


def test_unrelated_project_link_does_not_prevent_reading_actual_bundle(tmp_path):
    # Arrange
    bundle = _bundle(tmp_path / "data/users/bundle-reader/proj/demo/paper")
    outside = tmp_path / "unrelated-environment"
    outside.mkdir()
    (bundle / ".venv").symlink_to(outside, target_is_directory=True)
    # Act
    with override_settings(BASE_DIR=tmp_path):
        loaded = hub_resolver(_request(bundle)).source.load()
    # Assert
    assert loaded.root == bundle


@pytest.mark.parametrize("missing", ["manuscript.tex", "claims.json"])
@pytest.mark.parametrize("surface", ["viewer_page", "api_dispatch"])
def test_missing_leaf_members_become_empty_state_or_not_found(
    tmp_path, missing, surface
):
    from scitex_live_paper import mount

    bundle = _bundle(tmp_path / "data/users/bundle-reader/proj/demo/paper")
    (bundle / missing).unlink()
    patterns, _ = mount(resolver=hub_resolver)
    callback = next(pattern.callback for pattern in patterns if pattern.name == surface)
    request = _request(bundle)
    kwargs = {"endpoint": "api/dashboard"} if surface == "api_dispatch" else {}
    with override_settings(BASE_DIR=tmp_path, DEBUG=True, VITE_USE_BUILD=False):
        response = callback(request, **kwargs)
    if surface == "viewer_page":
        assert (
            response.status_code == 200
            and b'data-empty-reason="No LivePaper bundle' in response.content
        )
    else:
        assert response.status_code == 404


@pytest.mark.parametrize("surface", ["viewer_page", "api_dispatch"])
def test_malformed_leaf_content_remains_a_real_server_error(tmp_path, surface):
    from scitex_live_paper import mount

    bundle = _bundle(tmp_path / "data/users/bundle-reader/proj/demo/paper")
    (bundle / "claims.json").write_text("not-json")
    patterns, _ = mount(resolver=hub_resolver)
    callback = next(pattern.callback for pattern in patterns if pattern.name == surface)
    kwargs = {"endpoint": "api/dashboard"} if surface == "api_dispatch" else {}
    with override_settings(BASE_DIR=tmp_path):
        response = callback(_request(bundle), **kwargs)
    assert (
        response.status_code == 500 and b"Invalid LivePaper bundle" in response.content
    )


@pytest.mark.parametrize(
    ("project", "named"),
    [("selected", ("project", "selected")), ("remembered", ("user", None))],
)
def test_an_article_opened_by_its_path_names_its_own_project_only(
    tmp_path, project, named
):
    # Arrange: the bundle lies in "selected"; the address names *project*.
    projects = tmp_path / "data/users/bundle-reader/proj"
    article = _bundle(projects / "selected" / "published" / "v2")
    (projects / "remembered").mkdir()
    (tmp_path / "project-preference.json").write_text('{"project": "remembered"}')

    class FilesystemStorage:
        def project_path(self, project_id, request):
            return str(projects / project_id)

        def can_write(self, project_id, request):
            return False

    request = RequestFactory().get(
        "/apps/live-paper/", {"working_dir": str(article), "project": project}
    )
    request.user = SimpleNamespace(username="bundle-reader", is_authenticated=True)
    # Act
    with override_settings(
        BASE_DIR=tmp_path,
        SCITEX_APP_MODE="hub",
        SCITEX_PROJECT_PROVIDER=f"{__name__}.FixtureProjectProvider",
        SCITEX_PROJECT_STORAGE=FilesystemStorage(),
    ):
        hub_resolver(request)
    # Assert
    selection = request.live_paper_view_selection
    assert (selection.scope, selection.id) == named


@pytest.mark.parametrize(
    ("project", "expected"),
    [
        (
            "selected",
            "/bundle-reader/selected/blob/.scitex/writer/live-paper/bundle/data/gdp.csv",
        ),
        ("remembered", None),
    ],
)
def test_numbers_of_an_article_opened_by_its_path_link_to_its_own_project_only(
    tmp_path, project, expected
):
    # Arrange: an app's link names the bundle's folder and *project*.
    projects = tmp_path / "data/users/bundle-reader/proj"
    article = _bundle(projects / "selected" / ".scitex/writer/live-paper/bundle")
    (projects / "remembered").mkdir()

    class FilesystemStorage:
        def project_path(self, project_id, request):
            return str(projects / project_id)

        def can_write(self, project_id, request):
            return False

    request = RequestFactory().get(
        "/apps/live-paper/", {"working_dir": str(article), "project": project}
    )
    request.user = SimpleNamespace(username="bundle-reader", is_authenticated=True)
    # Act
    with override_settings(
        BASE_DIR=tmp_path,
        SCITEX_APP_MODE="hub",
        SCITEX_PROJECT_PROVIDER=f"{__name__}.FixtureProjectProvider",
        SCITEX_PROJECT_STORAGE=FilesystemStorage(),
    ):
        hub_resolver(request)
    links = getattr(request, "live_paper_evidence_links", None)
    # Assert
    assert (links and links(Path("data/gdp.csv"))["file"]) == expected


def test_explicit_project_resource_read_preserves_committed_selection(tmp_path):
    import json

    projects = tmp_path / "data/users/bundle-reader/proj"
    selected = _bundle(projects / "selected")
    _bundle(projects / "remembered")
    preference = tmp_path / "project-preference.json"
    preference.write_text(json.dumps({"project": "remembered"}))
    before = preference.read_bytes()

    class FilesystemStorage:
        def project_path(self, project_id, request):
            root = (projects / project_id).resolve()
            return str(root) if root.parent == projects and root.is_dir() else None

        def can_write(self, project_id, request):
            return False

    request = RequestFactory().get(
        "/apps/live-paper/api/dashboard", {"project": "selected"}
    )
    request.user = SimpleNamespace(username="bundle-reader", is_authenticated=True)
    with override_settings(
        BASE_DIR=tmp_path,
        SCITEX_APP_MODE="hub",
        SCITEX_PROJECT_PROVIDER=f"{__name__}.FixtureProjectProvider",
        SCITEX_PROJECT_STORAGE=FilesystemStorage(),
    ):
        context = hub_resolver(request)
    assert (
        context.source.load().root,
        request.live_paper_view_selection.scope,
        request.live_paper_view_selection.id,
        request.live_paper_project_tools_url,
        request.live_paper_evidence_links(Path("data/run #1.py")),
        request.live_paper_evidence_links(Path("README.md")),
        preference.read_bytes(),
    ) == (
        selected,
        "project",
        "selected",
        "/bundle-reader/selected/",
        {
            "file": "/bundle-reader/selected/blob/data/run%20%231.py",
            "folder": "/bundle-reader/selected/data/",
        },
        {
            "file": "/bundle-reader/selected/blob/README.md",
            "folder": "/bundle-reader/selected/",
        },
        before,
    )


def test_authored_bundle_evidence_link_opens_the_nested_project_file():
    # Arrange
    from apps.workspace.live_paper_app.mount import project_evidence_links

    project = {"username": "bundle-reader", "slug": "selected"}
    links_for = project_evidence_links(
        project, source_prefix=Path("data/live_paper/bundle")
    )

    # Act
    links = links_for(Path("summary.csv"))

    # Assert
    assert (
        links["file"]
        == "/bundle-reader/selected/blob/data/live_paper/bundle/summary.csv"
    )


@pytest.mark.parametrize(
    ("relpath", "expected"),
    [
        (".scitex/writer/live-paper/bundle", Path(".scitex/writer/live-paper/bundle")),
        ("data/live_paper/bundle", Path("data/live_paper/bundle")),
        (".scitex/live_paper/bundle", Path()),
        (".", Path()),
    ],
)
def test_authored_bundle_prefix_names_the_bundle_folder(tmp_path, relpath, expected):
    # Arrange
    from apps.workspace.live_paper_app.mount import authored_bundle_prefix

    resolved = (tmp_path / relpath).resolve()
    # Act
    prefix = authored_bundle_prefix(resolved, tmp_path)
    # Assert
    assert prefix == expected


def test_shared_project_uses_only_its_authorized_storage_root(tmp_path, monkeypatch):
    from scitex_sdk import host

    owner = tmp_path / "data/users/bundle-owner/proj"
    shared = _bundle(owner / "shared")
    sibling = _bundle(owner / "sibling")
    access = host.ProjectAccess("bundle-owner/shared", "Shared", shared, False)
    monkeypatch.setattr(host, "project_access", lambda request, **kwargs: access)
    request = RequestFactory().get(
        "/apps/live-paper/", {"project": access.id, "shared": "1"}
    )
    request.user = SimpleNamespace(username="bundle-reader", is_authenticated=True)
    with override_settings(BASE_DIR=tmp_path):
        context = hub_resolver(request)
        assert context.source.load().root == shared
        (shared / "claims.json").unlink()
        (shared / "claims.json").symlink_to(sibling / "claims.json")
        with pytest.raises(BundleAccessDenied):
            hub_resolver(request)
        alias = owner / "alias"
        alias.symlink_to(sibling, target_is_directory=True)
        access = host.ProjectAccess("bundle-owner/shared", "Shared", alias, False)
        with pytest.raises(BundleAccessDenied):
            hub_resolver(request)


@pytest.mark.django_db
def test_viewed_project_names_the_selected_project_for_the_tab_title():
    # Arrange
    from django.contrib.auth.models import User

    from apps.infra.project_app.models import Project
    from apps.workspace.live_paper_app.mount import viewed_project

    owner = User.objects.create_user(username="lp-title-owner", password="x-pw-title")
    project = Project.objects.create(
        owner=owner, name="paper-title", slug="paper-title", visibility="private"
    )
    # Act
    found = viewed_project("lp-title-owner/paper-title")
    # Assert
    assert found == project


@pytest.mark.django_db
def test_viewed_project_uses_the_requester_for_an_unqualified_selection():
    # Arrange
    from django.contrib.auth.models import User

    from apps.infra.project_app.models import Project
    from apps.workspace.live_paper_app.mount import viewed_project

    owner = User.objects.create_user(username="lp-title-self", password="x-pw-self")
    project = Project.objects.create(
        owner=owner, name="own-paper", slug="own-paper", visibility="private"
    )
    # Act
    found = viewed_project("own-paper", "lp-title-self")
    # Assert
    assert found == project


def test_viewed_project_is_none_for_a_selection_without_a_slug():
    # Arrange
    from apps.workspace.live_paper_app.mount import viewed_project

    # Act
    found = viewed_project("", "")
    # Assert
    assert found is None


def test_live_check_context_passes_the_project_root_and_only_same_site_app_urls(
    tmp_path,
):
    # Arrange: an app-built bundle opened with its live and rebuild links.
    import dataclasses

    from scitex_live_paper import BundleContext

    from apps.workspace.live_paper_app.mount import live_check_context

    known = {f.name for f in dataclasses.fields(BundleContext)}
    safe = RequestFactory().get(
        "/apps/live-paper/",
        {
            "live_url": "/apps/seri/articles/2027-01/p44/v1/live/?project=a/b",
            "rebuild_url": "/apps/seri/articles/2027-01/p44/rebuild/?project=a/b",
        },
    )
    unsafe = RequestFactory().get(
        "/apps/live-paper/",
        {"live_url": "https://evil.example/x", "rebuild_url": "//evil.example/y"},
    )

    # Act
    with_root = live_check_context(safe, tmp_path)
    hostile = live_check_context(unsafe, None)

    # Assert: the root always (when known); app links only when the installed
    # reader takes them; foreign links never.
    assert (
        with_root.get("resource_root"),
        "live_url" in with_root,
        "rebuild_url" in with_root,
        sorted(set(hostile) & {"resource_root", "live_url", "rebuild_url"}),
    ) == (
        tmp_path if "resource_root" in known else None,
        "live_url" in known,
        "rebuild_url" in known,
        [],
    )


def test_a_writer_published_bundle_opens_first_with_the_project_as_resource_root(
    tmp_path,
):
    # Arrange: a project whose Writer-published bundle sits under .scitex.
    import dataclasses

    from scitex_live_paper import BundleContext

    projects = tmp_path / "data/users/bundle-reader/proj"
    root = projects / "selected"
    _bundle(root / "data/live_paper/bundle")
    published = _bundle(root / ".scitex/writer/live-paper/bundle")

    class FilesystemStorage:
        def project_path(self, project_id, request):
            found = (projects / project_id).resolve()
            return str(found) if found.parent == projects and found.is_dir() else None

        def can_write(self, project_id, request):
            return False

    request = RequestFactory().get(
        "/apps/live-paper/api/dashboard", {"project": "selected"}
    )
    request.user = SimpleNamespace(username="bundle-reader", is_authenticated=True)

    # Act
    with override_settings(
        BASE_DIR=tmp_path,
        SCITEX_APP_MODE="hub",
        SCITEX_PROJECT_PROVIDER=f"{__name__}.FixtureProjectProvider",
        SCITEX_PROJECT_STORAGE=FilesystemStorage(),
    ):
        context = hub_resolver(request)

    # Assert: the published bundle wins; claim sources resolve beside it; the
    # live re-check gets the project folder when the reader takes it.
    takes_root = "resource_root" in {f.name for f in dataclasses.fields(BundleContext)}
    assert (
        context.source.load().root,
        request.live_paper_evidence_links(Path("data/gdp.csv"))["file"],
        getattr(context, "resource_root", None) if takes_root else root,
    ) == (
        published,
        "/bundle-reader/selected/blob/.scitex/writer/live-paper/bundle/data/gdp.csv",
        root,
    )


def test_live_check_triggers_default_to_open_visible_and_manual_without_polling():
    # Arrange
    from apps.workspace.live_paper_app.mount import live_check_triggers

    # Act
    default = live_check_triggers()
    with override_settings(
        SCITEX_HUB_LIVE_PAPER_CHECK_TRIGGERS="visible, bogus,visible,manual,interval:60"
    ):
        configured = live_check_triggers()

    # Assert: no interval unless configured; manual is the button; unknown dropped.
    assert (default, configured) == (
        ("open", "visible", "focus", "button"),
        ("visible", "button", "interval:60"),
    )


def test_links_stored_with_a_registered_bundle_win_over_the_query(tmp_path):
    # Arrange: an app registered its bundle with live and rebuild links.
    scitex_live_paper = pytest.importorskip("scitex_live_paper")
    if not hasattr(scitex_live_paper, "register_bundle"):
        pytest.skip("installed Live Paper has no bundle registry (#310)")
    import dataclasses

    from scitex_live_paper import BundleContext, register_bundle

    from apps.workspace.live_paper_app.mount import live_check_context

    bundle = _bundle(tmp_path / "out/articles/v1")
    register_bundle(
        tmp_path,
        bundle,
        app="seri",
        live_url="/apps/seri/articles/a/v1/live/?project=a/b",
        rebuild_url="/apps/seri/articles/a/rebuild/?project=a/b",
    )
    request = RequestFactory().get(
        "/apps/live-paper/", {"live_url": "/apps/other/live/"}
    )
    known = {f.name for f in dataclasses.fields(BundleContext)}

    # Act
    context = live_check_context(request, tmp_path, bundle)

    # Assert
    assert (context.get("live_url"), context.get("rebuild_url")) == (
        "/apps/seri/articles/a/v1/live/?project=a/b" if "live_url" in known else None,
        "/apps/seri/articles/a/rebuild/?project=a/b"
        if "rebuild_url" in known
        else None,
    )
