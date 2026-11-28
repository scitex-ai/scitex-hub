"""Read-only Live Paper of a project at ``/<owner>/<slug>/live/``.

Anyone may read a PUBLIC project's Live Paper here, signed in or not: the
manuscript, its registered claims and each claim's source file, hash and
session, and the provenance graph the bundle ships. This is the no-sign-up
demo. It shows a finished project and runs nothing.

Rules, all enforced before the Live Paper leaf sees the request:

* **Visibility is the only access rule.** ``visible_project_or_404`` is the
  same rule as every other ``/<owner>/<slug>/`` page: public projects are
  visible to anyone; private ones only to their owner, collaborators and
  staff; everything else is the 404 a missing project gets, so a stranger
  cannot tell a private project exists.
* **Read-only.** Only ``GET``/``HEAD`` and only the endpoints that read the
  bundle (``READ_ENDPOINTS``) are served. Comments, the event log,
  re-verification and port adapters are not reachable through this route
  for anyone, members included: they write, or run code, or read beyond the
  bundle. Members keep the full app at ``/apps/live-paper/``.
* **The bundle only.** The bundle directory comes from the project record,
  never from the request (``?working_dir=`` is ignored), and every member
  the leaf reads must stay inside the project without symbolic links
  (``load_bundle_in_scope``). Nothing touches the Clew store.
"""

from __future__ import annotations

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
#: ``api/claims/verify`` (re-verification), ``api/port/...`` (host adapters).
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

READ_METHODS = frozenset({"GET", "HEAD"})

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


def _read_only(view):
    """Visibility gate + read-only gate around one leaf view."""

    @wraps(view)
    def gated(request, username, slug, endpoint=None):
        from apps.infra.project_app.decorators import visible_project_or_404

        request.project = visible_project_or_404(request, username, slug)
        if request.method not in READ_METHODS:
            return JsonResponse(
                {"error": "This view is read-only."},
                status=405,
                headers={"Allow": "GET, HEAD"},
            )
        if endpoint is None:
            return view(request, username=username, slug=slug)
        if endpoint not in READ_ENDPOINTS:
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
