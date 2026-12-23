"""Read-only Live Paper of a project at ``/<owner>/<slug>/live/``.

Anyone may read the deployment's flagged public SHOWCASE project's Live Paper
here, signed in or not: the manuscript, its registered claims and each
claim's source file, hash and session, and the provenance graph the bundle
ships. This is the no-sign-up demo. It shows a finished project and runs
nothing.

Rules, all enforced before the Live Paper leaf sees the request:

* **Only the flagged showcase is open to outsiders.** The project must first
  pass ``visible_project_or_404`` (the rule of every ``/<owner>/<slug>/``
  page). Then a non-member reads it only when it is public AND named by
  ``SCITEX_HUB_SHOWCASE_PROJECT`` (``apps.infra.project_app.showcase``);
  members (owner, collaborators, staff) read their own project. Everything
  else is refused alike, so a stranger cannot tell a private project exists:
  the viewer page sends a signed-out visitor to sign in (then back), and
  shows a signed-in one a plain 404 page (``unavailable_page``); the API
  answers 404, for a private project the very 404 a missing project gets.
* **Rate limited.** ``ABUSE_LIMITS["endpoints"]["public_live_paper"]``
  (``config/settings/quotas.py``): per IP when signed out.
* **Read-only.** Only ``GET``/``HEAD`` and only the endpoints that read the
  bundle (``READ_ENDPOINTS``, plus the figure port ``api/port/figure/<id>``,
  whose ``figz`` files must also stay in scope) are served. Comments, the event log,
  re-verification and port adapters are not reachable through this route
  for anyone, members included: they write, or run code, or read beyond the
  bundle. Members keep the full app at ``/apps/live-paper/``.
* **The bundle only.** The bundle directory comes from the project record,
  never from the request (``?working_dir=`` is ignored), and every member
  the leaf reads must stay inside the project without symbolic links
  (``load_bundle_in_scope``). Nothing touches the Clew store.
* **No virus finding.** The paper names project files itself and the leaf reads
  them, so while the scan holds any file of the project back from this reader
  (``file_findings.kept_from``), its Live Paper is not served to them.
"""

from __future__ import annotations

import os
from functools import wraps
from pathlib import Path
from urllib.parse import urlencode

from django.http import Http404, HttpResponsePermanentRedirect, JsonResponse
from django.urls import path, reverse
from scitex_live_paper import (
    BundleContext,
    BundleNotFound,
    BundleSource,
    PaperState,
    RendererOptions,
    mount,
)

from .mount import bundle_directory, load_bundle_in_scope, project_evidence_links
from .paper_version import version_context

#: The leaf endpoints this route serves. Each one only reads the bundle (or,
#: for the evidence pages, the bundle's ``evidence-report.json`` and the
#: manuscript text and hash-checked files it names inside the project), and
#: invokes no evidence provider. Not served: ``api/comments`` and
#: ``api/event-log`` (they write sidecars), ``api/claim/verify`` and
#: ``api/claims/verify`` (re-verification), and every ``api/port/...`` adapter
#: except the figure port below.
READ_ENDPOINTS = frozenset(
    {
        "api/ping",
        "api/bundle-info",
        "api/claims",
        "api/dashboard",
        "api/pdf",
        "api/dag",
        # scitex-live-paper >= 0.5.40: what each sentence claim rests on, read
        # from the bundle's own evidence report (the reader's spines).
        "api/claim-supports",
        # What the reader asks for on opening, all of it reading: each source
        # file's hash compared now with the recorded one, unregistered numbers
        # in the PDF, and the size of the downloads. A shown paper that could
        # not compare its sources would not verify itself.
        "api/live-status",
        "api/claim-coverage",
        "api/download-sizes",
        "paper.html",
        "graph.html",
        "preview.json",
        "claim.json",
        "review.json",
        "review.txt",
        "assets",
    }
)

#: Endpoint prefixes this route serves. ``api/port/figure/<figure_id>`` is the
#: leaf's default figure adapter: it returns the bundle's own
#: ``figz/<figure_id>`` image for a claim that carries that id, with the
#: claim's recorded provenance, and runs nothing. Other ports (``snippet``,
#: ``claim-graph``) can be host adapters, so they stay closed.
FIGURE_PORT_PREFIX = "api/port/figure/"

READ_METHODS = frozenset({"GET", "HEAD"})


def is_read_endpoint(endpoint: str) -> bool:
    """Whether this route serves the leaf ``endpoint`` at all."""
    if endpoint in READ_ENDPOINTS:
        return True
    figure_id = endpoint.removeprefix(FIGURE_PORT_PREFIX)
    # Exactly one non-empty path segment after the figure-port prefix.
    return figure_id != endpoint and bool(figure_id) and "/" not in figure_id


NAMESPACE = "public_live_paper"

#: The comments endpoint answers read-only visitors with an empty list (the
#: leaf's ``scitex-live-paper.comments/v1`` list shape): nobody posts here,
#: and the viewer's comments pane needs no 404 to stay quiet.
COMMENTS_ENDPOINT = "api/comments"
READ_ONLY_COMMENTS = {
    "schema": "scitex-live-paper.comments/v1",
    "comments": [],
    "count": 0,
}


def _project_root(project) -> Path:
    try:
        return Path(project.get_local_path()).resolve()
    except Exception as exc:  # noqa: BLE001 — an unresolvable project is absent
        raise BundleNotFound("This project has no files yet.") from exc


def public_resolver(request, username, slug, **_url_kwargs) -> BundleContext:
    """Bundle of the already visibility-checked ``request.project``.

    The viewer's API is the canonical app's (``/apps/live-paper/api/``): its
    requests carry ``?project=<owner>/<slug>`` and come back through
    :func:`canonical_patterns` to this same read-only gate.
    """
    from scitex_sdk.ui.project_scope import ProjectSelection

    from apps.infra.project_app.services.filesystem.permissions import (
        validate_path_in_project,
    )

    project = request.project
    root = _project_root(project)
    directory = bundle_directory(root)
    resolved = directory.resolve()

    def inside_scope(path: Path) -> bool:
        # Inside the project, and reached without a symbolic link.
        return validate_path_in_project(root, path) and (
            Path(path).resolve() == Path(path).absolute()
        )

    bundle = load_bundle_in_scope(resolved, inside_scope, root)
    owner = {"username": username, "slug": slug}
    request.live_paper_evidence_links = project_evidence_links(owner)
    request.live_paper_project_tools_url = reverse("project_app:detail", kwargs=owner)
    # The picker shows the project on screen, not a remembered one.
    request.live_paper_view_selection = ProjectSelection(
        "project", f"{username}/{slug}"
    )
    api_ping = reverse("live_paper:api_dispatch", kwargs={"endpoint": "api/ping"})
    return BundleContext(
        source=BundleSource.from_bundle(bundle),
        # Default paper state: re-verification stays off.
        paper_state=PaperState(),
        api_base=api_ping.removesuffix("ping"),
        options=RendererOptions(embed_mode=False),
        # Manuscript text and evidence files are named project-relative by
        # the report; the leaf reads them through its rooted reader.
        resource_root=root,
        # The paper's version from the project repository's tags.
        **version_context(root),
    )


#: Rate-limit bucket of this route, with a limit of its own
#: (``config/settings/quotas.py``): per IP when signed out, per user when
#: signed in.
RATE_LIMIT_BUCKET = "public_live_paper"


def may_read(request, project, username: str, slug: str) -> bool:
    """Whether this request may read the project's Live Paper here.

    Members (owner, collaborators, staff) may read their own project. Anyone
    else only the deployment's flagged public showcase.
    """
    from apps.infra.project_app.decorators import is_project_member
    from apps.infra.project_app.showcase import is_showcase

    return is_showcase(project, username, slug) or is_project_member(
        request.user, project
    )


def _figure_in_scope(project, figure_id: str) -> bool:
    """Whether every ``figz`` file the figure port may read stays in scope.

    The leaf's figure adapter reads ``<bundle>/figz/<figure_id>.svg|png``
    itself, outside ``load_bundle_in_scope``. Hold those files to the same
    rule: inside the project and reached without a symbolic link.
    """
    from apps.infra.project_app.services.filesystem.permissions import (
        validate_path_in_project,
    )

    try:
        root = _project_root(project)
    except BundleNotFound:
        return False
    figz = bundle_directory(root) / "figz"
    for candidate in (figz / f"{figure_id}.svg", figz / f"{figure_id}.png"):
        if not os.path.lexists(candidate):
            continue
        if not validate_path_in_project(root, candidate) or (
            candidate.resolve() != candidate.absolute()
        ):
            return False
    return True


#: What a signed-in visitor reads when the paper is not theirs to open. It
#: names no project and covers both cases, so it never tells a private project
#: from a missing one.
UNAVAILABLE_MESSAGE = "This paper doesn't exist, or your account can't open it."


def unavailable_page(request):
    """The viewer page a visitor gets for a paper they may not read.

    Signed out: the sign-in page, then back to this same URL, for every
    project alike (missing, private or not shared), so the answer reveals
    nothing and a member who signs in lands on the paper. Signed in: a plain
    404 page with a link home (rendered here, not Django's error page).
    """
    from django.contrib.auth.views import redirect_to_login
    from django.shortcuts import render

    if not getattr(request.user, "is_authenticated", False):
        return redirect_to_login(request.get_full_path())
    return render(request, "404.html", {"message": UNAVAILABLE_MESSAGE}, status=404)


def _read_only(view):
    """Rate limit + visibility/showcase gate + read-only gate around a leaf view."""
    from apps.workspace.scholar_app.middleware.rate_limit import (
        rate_limit,
        refused_to_a_visitor,
    )

    @rate_limit(RATE_LIMIT_BUCKET, refused=refused_to_a_visitor)
    @wraps(view)
    def gated(request, username, slug, endpoint=None):
        from apps.infra.project_app.decorators import visible_project_or_404
        from apps.infra.project_app.services.file_findings import kept_from

        try:
            project = visible_project_or_404(request, username, slug)
            if not may_read(request, project, username, slug):
                # A public project that is not the flagged showcase: its Live
                # Paper is not served to outsiders. (Private projects already
                # got the missing-project 404 above, so nothing is revealed.)
                raise Http404("Project not found")
            if kept_from(request.user, project):
                raise Http404("Not available")
        except Http404:
            if endpoint is None and request.method in READ_METHODS:
                return unavailable_page(request)
            raise
        request.project = project
        if request.method not in READ_METHODS:
            return JsonResponse(
                {"error": "This view is read-only."},
                status=405,
                headers={"Allow": "GET, HEAD"},
            )
        if endpoint is None:
            return view(request, username=username, slug=slug)
        if endpoint == COMMENTS_ENDPOINT:
            # Nobody comments here; an empty list keeps the viewer quiet.
            return JsonResponse(READ_ONLY_COMMENTS)
        if not is_read_endpoint(endpoint):
            raise Http404("Not available in the read-only view")
        if endpoint.startswith(FIGURE_PORT_PREFIX) and not _figure_in_scope(
            project, endpoint.removeprefix(FIGURE_PORT_PREFIX)
        ):
            raise Http404("Not available in the read-only view")
        return view(request, endpoint, username=username, slug=slug)

    return gated


def canonical_url(username: str, slug: str, query=None) -> str:
    """``/apps/live-paper/?project=<owner>/<slug>``, the one Live Paper URL."""
    params = {key: value for key, value in (query or {}).items() if key != "project"}
    params = {"project": f"{username}/{slug}", **params}
    return reverse("live_paper:viewer_page") + "?" + urlencode(params, safe="/")


def _redirect_page(view):
    """``/<owner>/<slug>/live/`` moved to the app; its API keeps answering."""

    @wraps(view)
    def moved(request, username, slug, endpoint=None):
        if endpoint is None and request.method in READ_METHODS:
            return HttpResponsePermanentRedirect(
                canonical_url(username, slug, request.GET.dict())
            )
        return view(request, username, slug, endpoint=endpoint)

    return moved


def read_only_target(request):
    """``(owner, slug)`` when an ``/apps/live-paper/`` request is read-only.

    The app reads ``?project=<owner>/<slug>``. A signed-out visitor, or a
    signed-in user who is not a member of that project, gets the read-only
    gate (the flagged showcase, else the same 404 as a missing project).
    Members, requests without a named project, and explicit
    ``?working_dir=`` bundles keep the full, sign-in-gated app.
    """
    if request.GET.get("working_dir"):
        return None
    owner, _, slug = (request.GET.get("project") or "").strip().partition("/")
    if not owner or not slug or "/" in slug:
        return None
    user = getattr(request, "user", None)
    if getattr(user, "is_authenticated", False):
        from apps.infra.project_app.decorators import is_project_member
        from apps.infra.project_app.utils.project_lookup import (
            get_project_by_owner_slug,
        )

        # The gate's own lookup (user- or organisation-owned). A missing
        # project goes through the gate too, so it answers exactly like a
        # private one.
        try:
            project = get_project_by_owner_slug(owner, slug)
        except Http404:
            return owner, slug
        if is_project_member(user, project):
            return None
    return owner, slug


def canonical_patterns(full_patterns):
    """The app's patterns, each serving read-only visitors through the gate.

    ``full_patterns`` are the sign-in-gated app routes. The viewer page and
    the API dispatcher send a :func:`read_only_target` request to the
    read-only gate instead; every other route stays as it was.
    """
    read_only = {
        p.name: _read_only(p.callback)
        for p in mount(resolver=public_resolver)[0]
        if p.name in {"viewer_page", "api_dispatch"}
    }

    def dispatch(full_view, gated_view):
        @wraps(full_view)
        def view(request, *args, **kwargs):
            target = read_only_target(request)
            if target is None:
                return full_view(request, *args, **kwargs)
            owner, slug = target
            return gated_view(request, owner, slug, *args, **kwargs)

        return view

    return [
        path(str(p.pattern), dispatch(p.callback, read_only[p.name]), name=p.name)
        if p.name in read_only
        else p
        for p in full_patterns
    ]


def _patterns():
    leaf_patterns, app_namespace = mount(resolver=public_resolver)
    gated = [
        path(str(p.pattern), _redirect_page(_read_only(p.callback)), name=p.name)
        for p in leaf_patterns
    ]
    return gated, app_namespace


urlpatterns, app_namespace = _patterns()

# EOF
