"""``/demo/``: the guided, read-only demo of a finished public project.

A visitor who has not signed up sees a real SciTeX project end to end: its
data, its scripts, a figure, the compiled paper, and the paper's registered
numbers, each traceable to the file, hash and run that produced it. Nothing
executes (there is no visitor or guest execution identity); the page only
links into the project's public, read-only pages:

* ``/<owner>/<slug>/`` file pages for data, scripts and figures;
* ``/apps/live-paper/?project=<owner>/<slug>`` for the Live Paper (embedded,
  read-only for visitors).

Which project is shown is the deployment setting
``SCITEX_HUB_SHOWCASE_PROJECT`` (``owner/slug``), and only while that project
is public (``apps.infra.project_app.showcase``). Requests are rate limited
(``public_guided_demo`` in ``config/settings/quotas.py``; per IP when signed out). When the project is
missing, not public or has no Live Paper bundle, ``/demo/`` falls back to the
demo video catalogue rather than a dead end.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _

from apps.workspace.scholar_app.middleware.rate_limit import (
    rate_limit,
    refused_to_a_visitor,
)

logger = logging.getLogger("scitex")

#: Folders a step links to, first existing one wins. Generic SciTeX project
#: layout, not one project's paths.
DATA_DIRS = ("data/raw", "data")
SCRIPT_DIRS = ("scripts",)
FIGURE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")


def _first_dir(root: Path, candidates) -> str | None:
    for candidate in candidates:
        if (root / candidate).is_dir():
            return candidate
    return None


def _first_figure(bundle: Path, root: Path) -> str | None:
    """Project-relative path of the first figure the paper ships, if any."""
    figures = bundle / "figz"
    if not figures.is_dir():
        return None
    for path in sorted(figures.rglob("*")):
        if path.suffix.lower() in FIGURE_SUFFIXES and not path.is_symlink():
            return path.relative_to(root).as_posix()
    return None


def _recorded(bundle: Path, folder: str) -> list[dict]:
    """The files of *folder* the run read, with the hash it recorded for each."""
    try:
        report = json.loads((bundle / "evidence-report.json").read_text("utf-8"))
        nodes = [node for graph in report["graphs"].values() for node in graph["nodes"]]
        found = {
            node["label"]: node["hash"]
            for node in nodes
            if node["kind"] == "input" and node["label"].startswith(f"{folder}/")
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []
    return [{"name": name, "hash": found[name]} for name in sorted(found)][:3]


def visible_showcase():
    """``(project, owner, slug, root, bundle)`` of the visible showcase, or None."""
    from apps.infra.project_app.showcase import is_showcase, showcase_owner_slug
    from apps.infra.project_app.utils.project_lookup import (
        get_project_by_owner_slug,
    )
    from apps.workspace.live_paper_app.mount import bundle_directory

    flagged = showcase_owner_slug()
    if flagged is None:
        return None
    owner, slug = flagged
    try:
        project = get_project_by_owner_slug(owner, slug)
    except Http404:
        return None
    # The demo is for everyone, so only a PUBLIC showcase is shown, even to a
    # member who could open a private one.
    if not is_showcase(project, owner, slug):
        return None
    try:
        root = Path(project.get_local_path()).resolve()
    except Exception:  # noqa: BLE001 — a project without files has no demo
        logger.warning("showcase project %s/%s has no local path", owner, slug)
        return None
    bundle = bundle_directory(root)
    if not (bundle / "claims.json").is_file():
        return None
    return project, owner, slug, root, bundle


def _steps(owner, slug, root, bundle):
    project = {"username": owner, "slug": slug}
    steps = []
    data_dir = _first_dir(root, DATA_DIRS)
    if data_dir:
        steps.append(
            {
                "title": _("Data"),
                "text": _("The input data."),
                "recorded": _recorded(bundle, data_dir),
                "href": reverse(
                    "project_app:directory_browse",
                    kwargs={**project, "directory_path": data_dir},
                ),
            }
        )
    script_dir = _first_dir(root, SCRIPT_DIRS)
    if script_dir:
        steps.append(
            {
                "title": _("Scripts"),
                "text": _(
                    "The analysis code. The run recorded which files it read and wrote."
                ),
                "href": reverse(
                    "project_app:directory_browse",
                    kwargs={**project, "directory_path": script_dir},
                ),
            }
        )
    figure = _first_figure(bundle, root)
    if figure:
        steps.append(
            {
                "title": _("Figure"),
                "text": _("The figure, drawn by the recorded run."),
                "href": reverse(
                    "project_app:file_view", kwargs={**project, "file_path": figure}
                ),
                "image": reverse(
                    "project_app:file_view", kwargs={**project, "file_path": figure}
                )
                + "?mode=raw",
            }
        )
    steps.append(
        {
            "title": _("Paper"),
            "text": _(
                "The compiled manuscript, with every registered number highlighted."
            ),
            "href": "#demo-live-paper",
        }
    )
    steps.append(
        {
            "title": _("Trace a number"),
            "text": _(
                "Click a highlighted number: its source file, hash, run "
                "and provenance graph open beside it."
            ),
            "href": "#demo-live-paper",
        }
    )
    return steps


@rate_limit("public_guided_demo", refused=refused_to_a_visitor)
def guided_demo(request):
    """Render the guided demo, or send the visitor to the demo videos."""
    showcase = visible_showcase()
    if showcase is None:
        return redirect("public_app:demos")
    project, owner, slug, root, bundle = showcase
    from apps.workspace.live_paper_app.public import canonical_url

    from .visitor_question import visitor_question

    live_url = canonical_url(owner, slug)
    return render(
        request,
        "public_app/demo.html",
        {
            "showcase": project,
            "showcase_owner": owner,
            "project_url": reverse(
                "project_app:detail", kwargs={"username": owner, "slug": slug}
            ),
            "live_url": live_url,
            "live_embed_url": canonical_url(owner, slug, {"embed": "1"}),
            "steps": _steps(owner, slug, root, bundle),
            "ask": visitor_question(request),
        },
    )


# EOF
