"""``/papers/<alias>/``: a stable address for a paper the deployment publishes.

The address is a thin alias. It redirects to the one Live Paper URL,
``/apps/live-paper/?project=<owner>/<slug>``, which serves outsiders through
the read-only gate (``apps.workspace.live_paper_app.public``). Nothing is
rendered or read here, so the alias opens nothing the gate would not.

Which aliases exist is the deployment setting ``SCITEX_HUB_PUBLISHED_PAPERS``
(``apps.infra.project_app.showcase.published_papers``). An alias may name a
version (``/papers/clew/v0.1/``) that points at a pinned snapshot project. An
unknown alias is a 404. The redirect is temporary (302): what an alias points
at may change, e.g. when a newer version becomes the latest.
"""

from __future__ import annotations

from django.http import Http404
from django.shortcuts import redirect


def paper_alias(request, alias: str):
    """Redirect ``/papers/<alias>/`` to the paper's Live Paper."""
    from apps.infra.project_app.showcase import published_papers
    from apps.workspace.live_paper_app.public import canonical_url

    target = published_papers().get(alias.strip("/").lower())
    if target is None:
        raise Http404("No such paper")
    owner, slug = target
    return redirect(canonical_url(owner, slug, request.GET.dict()))


# EOF
