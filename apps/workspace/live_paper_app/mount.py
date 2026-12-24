"""Live Paper hub mount: per-request bundle resolution + leaf URL include.

Thin-hub wrapper (scholar pattern): the leaf owns views, the hub owns
auth gating (applied at the config/urls.py mount via the shared login
wrapper) and bundle resolution for the current request.
"""

from __future__ import annotations

from pathlib import Path

from django.utils.translation import gettext as _
from scitex_live_paper import (
    BundleContext,
    BundleError,
    BundleMissingError,
    BundleNotFound,
    BundleResolverError,
    BundleSource,
    PaperState,
    RendererOptions,
    mount,
)

from .built_bundle import (
    AUTHOR_BUNDLE_RELPATH,
    BUILT_BUNDLE_RELPATH,
    WRITER_BUNDLE_RELPATH,
    NotCompiled,
    refresh_built_bundle,
    writer_url,
)
from .paper_version import version_context


def hub_resolver(request, **url_kwargs) -> BundleContext:
    """Resolve the paper bundle for this request from ``?working_dir=``.

    Explicit deep links carry a bundle directory in ``working_dir``.
    Otherwise use the current authorized project, consistently for the
    viewer and its API calls. Named projects are scoped to their authorized
    storage root. Explicit directories stay inside the caller's jail.
    """
    from scitex_live_paper import BundleAccessDenied
    from scitex_sdk.ui.project_scope import ProjectSelection

    raw = (request.GET.get("working_dir") or "").strip()
    view_selection = None
    project_root = None  # the project's repository, for the paper's version
    if not raw:
        from scitex_sdk.host import AccessError, project_access

        try:
            # Resource GETs authorize through the host's actual providers without
            # changing the navigation preference shared with other app tabs.
            access = project_access(request, remember=False)
        except AccessError as exc:
            if exc.status == 404:
                raise BundleNotFound(
                    "no paper bundle selected in your projects"
                ) from exc
            if exc.status in {401, 403}:
                raise BundleAccessDenied("paper access is denied") from exc
            raise BundleResolverError(str(exc)) from exc
        # Before anything can fail: also a page without a paper names its project.
        _name_project(request, access.id)
        if "endpoint" not in url_kwargs:
            # The page (not its API calls) brings the built bundle up to date.
            try:
                _refresh_project_bundle(request, access)
            except BundleNotFound:
                # Nothing compiled in Writer; an app may have handed over a paper.
                if not readable_bundle(Path(access.root), request.user, request):
                    raise
        paper = readable_bundle(Path(access.root), request.user, request)
        raw = str(paper or access.root)
        view_selection = ProjectSelection("project", access.id)
        project_root = Path(access.root)
    candidate = Path(raw)
    if not candidate.is_absolute():
        raise BundleNotFound(f"paper path is not absolute: {raw!r}")
    try:
        resolved = candidate.resolve()
    except OSError as exc:
        raise BundleNotFound(f"paper path does not resolve: {raw!r}") from exc
    if not resolved.is_dir():
        raise BundleNotFound(f"paper bundle directory not found: {raw!r}")
    from apps.infra.project_app.services.filesystem.permissions import (
        validate_path_in_project,
    )

    if view_selection is not None:
        # The provider authorizes collaborators as well as the owner. A
        # named project nevertheless cannot redirect through a symlink.
        if candidate != resolved:
            raise BundleAccessDenied("paper is outside the selected project")

        def inside_scope(path):
            return candidate.resolve() == resolved and validate_path_in_project(
                resolved, path
            )
    else:
        named = _paper_of_named_project(request, resolved)

        def inside_scope(path):
            if named is None:
                return _inside_user_jail(request, path)
            return validate_path_in_project(named, path)

    if not inside_scope(resolved):
        raise BundleAccessDenied("paper is outside your workspace")
    # Presentation follows this authorized resource, not a different tab's
    # globally remembered project. Keep it even when the bundle is absent.
    if view_selection is None:
        request.live_paper_view_selection = ProjectSelection("user", None)

    from django.urls import reverse

    api_ping = reverse("live_paper:api_dispatch", kwargs={"endpoint": "api/ping"})
    try:
        bundle = load_bundle_in_scope(resolved, inside_scope, project_root or resolved)
    except BundleNotFound:
        if view_selection is None:
            raise
        # Compiled, but no bundle could be built: say what to do, not why.
        raise BundleNotFound(
            _("Compile your manuscript again, then reopen this page."),
            title=_("Your Live Paper is not ready yet"),
            action_label=_("Open Writer"),
            action_url=writer_url(view_selection.id),
        ) from None
    if view_selection is not None:
        project = _project_kwargs(request, access.id)
        if not url_kwargs:
            request.live_paper_project_tools_url = reverse(
                "project_app:detail", kwargs=project
            )
        request.live_paper_evidence_links = project_evidence_links(
            project,
            source_prefix=authored_bundle_prefix(resolved, Path(access.root)),
        )
        request.live_paper_open_with_url = reverse("api-hub_artifact_openers_list")
    if project_root is None and raw and request.GET.get("project"):
        # An app-built bundle opened by path names its project too; with the
        # project authorized and the bundle inside it, the reader can re-check
        # claims against the project's current files.
        access = _authorized_project(request, resolved)
        if access is not None:
            project_root = Path(access.root)
            _name_project(request, access.id)
            # Its numbers link to the project's files, like a paper opened by project.
            request.live_paper_evidence_links = project_evidence_links(
                _project_kwargs(request, access.id),
                source_prefix=authored_bundle_prefix(resolved, project_root),
            )
    return BundleContext(
        source=BundleSource.from_bundle(bundle),
        paper_state=PaperState(),
        api_base=api_ping.removesuffix("ping"),
        options=RendererOptions(embed_mode=False),
        # The paper's version from the project repository's tags.
        **(version_context(project_root) if project_root is not None else {}),
        **live_check_context(request, project_root, resolved),
    )


def _bundle_context_fields() -> set[str]:
    import dataclasses

    try:
        return {f.name for f in dataclasses.fields(BundleContext)}
    except TypeError:
        return set()


def _same_site_app_path(value: object) -> bool:
    from apps.infra.llm_app.assistant.actions import is_safe_open_url

    return is_safe_open_url(value)


def _registered(root) -> list:
    """Bundles apps registered with Live Paper (scitex-live-paper#310), if any."""
    try:
        from scitex_live_paper import registered_bundles
    except ImportError:  # an older reader: no registry
        return []
    return registered_bundles(root)


def _registered_links(project_root, bundle_dir) -> dict:
    """``live_url`` / ``rebuild_url`` stored with the registered *bundle_dir*."""
    if project_root is None or bundle_dir is None:
        return {}
    root = Path(project_root).resolve()
    for entry in _registered(project_root):
        if (root / entry.path).resolve() == Path(bundle_dir).resolve():
            return {"live_url": entry.live_url, "rebuild_url": entry.rebuild_url}
    return {}


def live_check_context(request, project_root, bundle_dir=None) -> dict:
    """What Live Paper's live re-check needs from its host (scitex-live-paper#309).

    * ``resource_root``: the project folder, so each claim's project source
      can be re-hashed against the bundle (only for an authorized project).
    * ``live_url`` / ``rebuild_url``: stored with the bundle when the app
      registered it (``scitex_live_paper.register_bundle``, #310); otherwise
      the query parameters an app's link carries. Same-site ``/apps/...``
      paths only. Generic: any app may supply them.
    * ``live_check_triggers``: when the reader re-checks (operator,
      2026-12-17): on open, when the tab becomes visible or focused, and on
      the reader's 再確認 button - no fixed-interval poll. Hashing is
      mtime-gated, so these checks are cheap. Setting
      ``SCITEX_HUB_LIVE_PAPER_CHECK_TRIGGERS`` (default
      ``open,visible,focus,button``; ``interval:<seconds>`` is opt-in).

    Keys the installed Live Paper does not know are left out, so an older
    reader keeps working.
    """
    known = _bundle_context_fields()
    context = {}
    if project_root is not None and "resource_root" in known:
        context["resource_root"] = Path(project_root)
    registered = _registered_links(project_root, bundle_dir)
    for key in ("live_url", "rebuild_url"):
        value = registered.get(key) or request.GET.get(key, "")
        if key in known and value and _same_site_app_path(value):
            context[key] = value
    if "live_check_triggers" in known:
        context["live_check_triggers"] = live_check_triggers()
    return context


DEFAULT_CHECK_TRIGGERS = ("open", "visible", "focus", "button")


def live_check_triggers() -> tuple[str, ...]:
    """The configured re-check triggers (Live Paper's names), known ones only.

    ``open``, ``visible``, ``focus``, ``button`` (``manual`` is the button),
    and the opt-in ``interval:<seconds>``.
    """
    import re

    from django.conf import settings

    raw = getattr(settings, "SCITEX_HUB_LIVE_PAPER_CHECK_TRIGGERS", "")
    chosen = []
    for token in str(raw or "").split(","):
        token = token.strip()
        token = "button" if token == "manual" else token
        if token in DEFAULT_CHECK_TRIGGERS or re.fullmatch(r"interval:\d+", token):
            chosen.append(token)
    return tuple(dict.fromkeys(chosen)) or DEFAULT_CHECK_TRIGGERS


def _name_project(request, project_id: str) -> None:
    """Show the project *project_id*, which the caller has authorized, around the page.

    The project picker follows ``live_paper_view_selection``. The tab title and
    the workspace panes read ``request.project`` before the remembered project,
    so they name the paper on screen, not the one of another tab.
    """
    from scitex_sdk.ui.project_scope import ProjectSelection

    request.live_paper_view_selection = ProjectSelection("project", project_id)
    viewed = viewed_project(project_id, getattr(request.user, "username", "") or "")
    if viewed is not None:
        request.project = viewed


def _project_kwargs(request, project_id: str) -> dict:
    """The address parts of a project named ``owner/slug``, or ``slug`` for one's own."""
    owner, _sep, slug = project_id.rpartition("/")
    return {"username": owner or request.user.username, "slug": slug}


def _authorized_project(request, bundle_dir: Path):
    """Access to the named project when the caller may read it and the bundle is inside."""
    from scitex_sdk.host import project_access

    from apps.infra.project_app.services.filesystem.permissions import (
        validate_path_in_project,
    )

    try:
        access = project_access(request, remember=False)
    except Exception:  # noqa: BLE001 - optional context: no project, no re-check
        return None
    root = Path(access.root)
    try:
        inside = validate_path_in_project(root, bundle_dir)
    except Exception:  # noqa: BLE001
        inside = False
    return access if inside else None


def _paper_of_named_project(request, bundle_dir: Path) -> Path | None:
    """The root of the project the address names, when the paper at *bundle_dir* is
    for this person because they were invited to that project; else ``None``, and
    the folder has to be their own.

    An app opens its paper by folder AND project (SERI's articles). For the
    owner the folder is their own; for somebody invited it is not. A paper that an app
    registered is for whoever may open that app or look at its pages here, as in
    :func:`readable_bundle`.
    """
    if not request.GET.get("project"):
        return None
    access = _authorized_project(request, bundle_dir)
    if access is None:
        return None
    root = Path(access.root)
    for entry in _registered(root):
        if entry.directory(root).resolve() == bundle_dir:
            return root if _opens_results_of(entry.app, request.user, request) else None
    return root


def viewed_project(selection_id: str, default_owner: str = ""):
    """The ``Project`` named ``[owner/]slug`` by an already-authorized selection.

    Display only: the caller has authorized the selection before asking, so
    this never grants access. ``None`` when the id names no project or the
    project registry cannot be read (the page then keeps its default title,
    as the workspace context processor does for the remembered project).
    """
    owner, _sep, slug = selection_id.rpartition("/")
    owner = owner or default_owner
    if not owner or not slug:
        return None
    try:
        from apps.infra.project_app.models import Project

        return Project.objects.filter(owner__username=owner, slug=slug).first()
    except Exception:  # noqa: BLE001 — display context must never fail the page
        return None


def project_evidence_links(project: dict, *, source_prefix: Path = Path()):
    """``file_path -> {"file", "folder"}`` links into the project's file pages.

    ``project`` is ``{"username": owner, "slug": slug}``. The file pages apply
    the project's own visibility rule. Authored bundle files are relative to
    the bundle, so their project URLs use its directory as a prefix.
    """
    from django.urls import reverse

    def evidence_links(file_path: Path) -> dict[str, str]:
        file_path = source_prefix / file_path
        folder = file_path.parent
        return {
            "file": reverse(
                "project_app:file_view",
                kwargs={**project, "file_path": file_path.as_posix()},
            ),
            "folder": (
                reverse(
                    "project_app:directory_browse",
                    kwargs={**project, "directory_path": folder.as_posix()},
                )
                if folder.parts
                else reverse("project_app:detail", kwargs=project)
            ),
        }

    return evidence_links


def authored_bundle_prefix(resolved: Path, root: Path) -> Path:
    """The project-relative folder of an authored bundle at ``resolved``.

    Authored bundles (app-registered ones in ``bundles.json``, Writer's under
    ``.scitex/writer/live-paper``, or the research template's
    ``data/live_paper``) name their source files relative to the bundle
    directory, so evidence links need this prefix to open the project file.
    Any other bundle names files from the project root.
    """
    relpaths = (
        *(entry.path for entry in _registered(root)),
        WRITER_BUNDLE_RELPATH,
        AUTHOR_BUNDLE_RELPATH,
    )
    root = root.resolve()
    for relpath in relpaths:
        if resolved == root / relpath:
            return Path(relpath)
    return Path()


#: Where a project keeps its Live Paper bundle, most specific first: the one
#: Writer publishes (SERI and other Writer flows), the research template's
#: ``make live-paper-build`` output, the one built here from the compiled
#: manuscript, then a bundle placed at the project root (manuscript +
#: claims.json). Keep in step with scitex_live_paper.project_bundle.
BUNDLE_LOCATIONS = (
    WRITER_BUNDLE_RELPATH,
    AUTHOR_BUNDLE_RELPATH,
    BUILT_BUNDLE_RELPATH,
    ".",
)


def _refresh_project_bundle(request, access) -> None:
    """Build the project's bundle from its compiled manuscript (see built_bundle)."""
    try:
        refresh_built_bundle(request, access.id, Path(access.root))
    except NotCompiled:
        raise BundleNotFound(
            _(
                "Compile it once in Writer to read it here, "
                "with its numbers linked to their sources."
            ),
            title=_("Your paper is not compiled yet"),
            action_label=_("Open Writer"),
            action_url=writer_url(access.id),
        ) from None


def _opens_results_of(app: str, user, request=None) -> bool:
    """Whether *user* may open *app*, or look at its pages in this project."""
    from apps.infra.workspace_app.registry import get_module
    from apps.workspace.apps_app.services.app_audience import can_see_app
    from apps.workspace.apps_app.services.look_only import may_look

    if get_module(app) is None:
        return False
    return can_see_app(user, app) or (
        request is not None and may_look(request, app) is not None
    )


def readable_bundle(root: Path, user, request=None) -> Path | None:
    """The paper *user*, a signed-in reader of the project, gets, or ``None``.

    As in the package: papers an app registered (SERI's articles) come first, the
    most recent one first. But a right to read the project is not a right to
    every app's results: such a paper is shown only to somebody who may open the
    app that made it, or who may look at that app's pages in this project
    (``apps_app.services.look_only``, with *request*). An app this Hub does not
    know counts as one they may not.
    """
    for entry in _registered(root):
        if not _opens_results_of(entry.app, user, request):
            continue
        folder = entry.directory(root)
        if (folder / "claims.json").is_file():
            return folder
    placed = bundle_directory(root)
    return placed if (placed / "claims.json").is_file() else None


def bundle_directory(root: Path) -> Path:
    """The bundle of a PUBLIC page: the first location with ``claims.json``.

    Only where the author or the Hub placed a paper. One that an app registered
    may be a draft and is never published by being found here.

    Falls back to the project root, so a project without any bundle still
    resolves to a directory and gets the viewer's "no bundle" empty state.
    Containment of the result is checked by the caller, like any directory.
    """
    for location in BUNDLE_LOCATIONS:
        candidate = root / location
        if (candidate / "claims.json").is_file():
            return candidate
    return root


def load_bundle_in_scope(resolved: Path, inside_scope, root: Path):
    """Parse the bundle at ``resolved``; every member the leaf reads stays in scope.

    ``inside_scope(path) -> bool`` is the caller's containment rule (a
    project's root, or the caller's data jail). ``root`` is the folder the leaf
    opens the files in, without following a link: the project, or the bundle
    itself when it was opened by its path. Raises the leaf's resolver
    errors: ``BundleAccessDenied`` for anything outside the scope,
    ``BundleNotFound`` when the directory holds no bundle and
    ``BundleResolverError`` for a malformed one.
    """
    from scitex_live_paper import BundleAccessDenied
    from scitex_live_paper.bundle import load

    def _load():
        # Bundle members are opened by the leaf after resolution. Refuse
        # symlink-bearing bundles so a nested manuscript/claims/figz link
        # cannot cross the scope through an otherwise safe directory.
        if not inside_scope(resolved):
            raise BundleAccessDenied("paper is outside your workspace")
        # A project may also contain unrelated source/runtime links. Check
        # only members the renderer reads, not the entire project tree.
        for name in (
            "manuscript.pdf",
            "manuscript.tex",
            "claims.json",
            "dag.mmd",
            "provenance.yaml",
            "state.yaml",
            "figz",
        ):
            member = resolved / name
            if (member.exists() or member.is_symlink()) and not inside_scope(member):
                raise BundleAccessDenied(
                    "paper bundle member is outside your workspace"
                )
        figures = resolved / "figz"
        if figures.is_dir() and any(
            member.is_symlink() for member in figures.rglob("*")
        ):
            raise BundleAccessDenied("paper figures must not contain symbolic links")
        return load(resolved, inside=root)

    # A directory need not be a LivePaper bundle. Let the leaf's parser
    # decide once, before rendering a shell that would start failing every
    # lazy API request. Preserve malformed-content failures.
    try:
        return _load()
    except BundleMissingError as exc:
        raise BundleNotFound(
            "No LivePaper bundle in the selected directory. Open a bundle "
            "containing manuscript.pdf or manuscript.tex and claims.json."
        ) from exc
    except BundleError as exc:
        raise BundleResolverError(f"Invalid LivePaper bundle: {exc}") from exc


def _inside_user_jail(request, path: Path) -> bool:
    """Containment in the caller's data jail (component-wise)."""
    try:
        from apps.infra.project_app.services.filesystem.permissions import (
            validate_path_in_user_jail,
        )

        return bool(validate_path_in_user_jail(request.user, path))
    except Exception:
        return False


urlpatterns, app_namespace = mount(resolver=hub_resolver)

# EOF
