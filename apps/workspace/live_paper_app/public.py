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
  else is a 404; for a private project it is the very 404 a missing project
  gets, so a stranger cannot tell it exists.
* **Rate limited.** The existing tier limiter
  (``scholar_app.middleware.rate_limit``): per IP when signed out.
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
"""

from __future__ import annotations

import os
from functools import wraps
from pathlib import Path

from django.http import Http404, JsonResponse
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


def _project_root(project) -> Path:
    try:
        return Path(project.get_local_path()).resolve()
    except Exception as exc:  # noqa: BLE001 — an unresolvable project is absent
        raise BundleNotFound("This project has no files yet.") from exc


def public_resolver(request, username, slug, **_url_kwargs) -> BundleContext:
    """Bundle of the already visibility-checked ``request.project``."""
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

    bundle = load_bundle_in_scope(resolved, inside_scope)
    owner = {"username": username, "slug": slug}
    request.live_paper_evidence_links = project_evidence_links(owner)
    request.live_paper_project_tools_url = reverse("project_app:detail", kwargs=owner)
    api_ping = reverse(
        f"project_app:{NAMESPACE}:api_dispatch",
        kwargs={**owner, "endpoint": "api/ping"},
    )
    return BundleContext(
        source=BundleSource.from_bundle(bundle),
        # Default paper state: re-verification stays off.
        paper_state=PaperState(),
        api_base=api_ping.removesuffix("ping"),
        options=RendererOptions(embed_mode=False),
        # Manuscript text and evidence files are named project-relative by
        # the report; the leaf reads them through its rooted reader.
        resource_root=root,
    )


#: Rate-limit bucket of this route. It has no endpoint override, so each
#: caller gets the existing tier limit: per IP when signed out (the anonymous
#: tier), per user when signed in.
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


def _read_only(view):
    """Rate limit + visibility/showcase gate + read-only gate around a leaf view."""
    from apps.workspace.scholar_app.middleware.rate_limit import rate_limit

    @rate_limit(RATE_LIMIT_BUCKET)
    @wraps(view)
    def gated(request, username, slug, endpoint=None):
        from apps.infra.project_app.decorators import visible_project_or_404

        project = visible_project_or_404(request, username, slug)
        if not may_read(request, project, username, slug):
            # A public project that is not the flagged showcase: its Live
            # Paper is not served to outsiders. (Private projects already got
            # the missing-project 404 above, so nothing private is revealed.)
            raise Http404("Project not found")
        request.project = project
        if request.method not in READ_METHODS:
            return JsonResponse(
                {"error": "This view is read-only."},
                status=405,
                headers={"Allow": "GET, HEAD"},
            )
        if endpoint is None:
            return view(request, username=username, slug=slug)
        if not is_read_endpoint(endpoint):
            raise Http404("Not available in the read-only view")
        if endpoint.startswith(FIGURE_PORT_PREFIX) and not _figure_in_scope(
            project, endpoint.removeprefix(FIGURE_PORT_PREFIX)
        ):
            raise Http404("Not available in the read-only view")
        return view(request, endpoint, username=username, slug=slug)

    return gated


def _patterns():
    leaf_patterns, app_namespace = mount(resolver=public_resolver)
    gated = [
        path(str(p.pattern), _read_only(p.callback), name=p.name) for p in leaf_patterns
    ]
    return gated, app_namespace


urlpatterns, app_namespace = _patterns()

# EOF
