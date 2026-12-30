#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Sample content laid onto a new "SciTeX Minimal" project, with real lineage.

A Minimal clone holds only ``.scitex/`` stubs. The starter pipeline comes from
scitex-template (``add_starter_pipeline``): a tiny dataset, its config and one
``@stx.session`` script, ``scripts/analyze_sample.py``, that draws the figure,
saves a summary and registers the two numbers the abstract cites as claims.
The Hub adds three classic references.

At creation the Hub runs that script once (``record_starter_run``), as a
normal Python run in the new project, bound to the project's own Clew store,
the store a researcher's runs use. So the abstract's numbers trace back to
data -> script -> figure/summary from the first visit. Without a project
store the script still runs, unrecorded (``--no-claims``, capture off, no
store opened), so the project has its figure; the abstract keeps plain
numbers, and running the script later with a store records the claims.
"""

import logging
import os
import sys
from pathlib import Path

from ..writer_workspace_layout import WRITER_WORKSPACE_RELPATH

logger = logging.getLogger(__name__)

PAYLOAD_ROOT = Path(__file__).resolve().parent / "payload"
PROJECT_PAYLOAD_DIR = PAYLOAD_ROOT / "project"
REFERENCES_RELPATH = "references.bib"
WRITER_BIBLIOGRAPHY_RELPATH = "00_shared/bib_files/bibliography.bib"
#: One starter run at creation; the script takes a few seconds.
STARTER_RUN_TIMEOUT_SECONDS = 180

SAMPLE_RELPATHS = (
    "data/sample.csv",
    "config/PATH.yaml",
    "config/STARTER.yaml",
    "scripts/analyze_sample.py",
    REFERENCES_RELPATH,
)


def _copy_references(project_path: Path) -> None:
    target = project_path / REFERENCES_RELPATH
    if not target.exists():
        target.write_bytes((PROJECT_PAYLOAD_DIR / REFERENCES_RELPATH).read_bytes())


def _append_references_to_writer_bibliography(writer_dir: Path) -> None:
    bibliography = writer_dir / WRITER_BIBLIOGRAPHY_RELPATH
    if not bibliography.is_file():
        return
    references = (PROJECT_PAYLOAD_DIR / REFERENCES_RELPATH).read_text(encoding="utf-8")
    existing = bibliography.read_text(encoding="utf-8")
    if "pearson_1901_closest_fit" in existing:
        return
    bibliography.write_text(
        existing.rstrip("\n") + "\n\n" + references, encoding="utf-8"
    )


def seed_first_project_samples(project_path) -> list[Path]:
    """Write the starter pipeline, the plain-number abstract and references."""
    from scitex_template import add_starter_pipeline

    project_path = Path(project_path)
    writer_dir = project_path / WRITER_WORKSPACE_RELPATH
    written = add_starter_pipeline(
        project_path, writer_dir=writer_dir if writer_dir.is_dir() else None
    )
    _copy_references(project_path)
    if writer_dir.is_dir():
        _append_references_to_writer_bibliography(writer_dir)
    logger.info(
        f"Seeded first-project samples into {project_path} ({len(written)} files)"
    )
    return written


def try_seed_first_project_samples(project_path) -> bool:
    """Seed, logging instead of raising: samples must never fail project creation."""
    try:
        seed_first_project_samples(project_path)
        return True
    except Exception as exc:
        logger.error(
            f"First-project sample seeding failed for {project_path}: {exc}",
            exc_info=True,
        )
        return False


#: What the starter run inherits from the Hub process: enough to find the
#: interpreter, its packages and a writable home -- never the Hub's own
#: settings or credentials.
INHERITED_ENV = (
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "TMPDIR",
    "VIRTUAL_ENV",
    "PYTHONPATH",
    "SCITEX_DIR",
    "MPLCONFIGDIR",
    "ORT_DISABLE_TELEMETRY",
)


def _run_env(access=None) -> dict:
    """A minimal environment for the run; bound to the project's store if any."""
    env = {name: os.environ[name] for name in INHERITED_ENV if name in os.environ}
    env["MPLBACKEND"] = "Agg"
    if access is not None:
        env["SCITEX_STORE_DSN"] = access.dsn
        env["SCITEX_CLEW_PROJECT"] = access.project_scope
    return env


def _project_store(request, project):
    from scitex_sdk.host import CapabilityUnavailable, store_access

    try:
        return store_access(request, f"{project.owner.username}/{project.slug}")
    except CapabilityUnavailable as exc:
        logger.info("No project store for %s: %s", project.slug, exc)
        return None


def record_first_project_run(request, project, project_path) -> bool:
    """Run the starter script once; recorded in the project's own Clew store.

    Returns True when the run was recorded and its claims registered. With
    no store for the project the script runs unrecorded (figure and summary,
    no claims, no store opened) and this returns False. A failure is logged
    and leaves the plain abstract in place, never failing project creation.
    """
    return run_first_project_starter(_project_store(request, project), project_path)


def first_project_run_step(request, project, project_path):
    """The starter run as a step that needs no request, for after the response.

    The step acts as this request's user and opens the project's store itself:
    creating the store of a new project took 9.5 s on dev (2026-12-22), and the
    next page needs none of it.
    """
    from django.contrib.auth import get_user_model
    from django.http import HttpRequest

    user_id = request.user.pk

    def step():
        later = HttpRequest()
        later.user = get_user_model().objects.get(pk=user_id)
        return run_first_project_starter(_project_store(later, project), project_path)

    return step


def run_first_project_starter(access, project_path) -> bool:
    """Run the starter script, recorded in ``access``'s store when there is one."""
    from scitex_template import record_starter_run, run_starter_pipeline

    project_path = Path(project_path)
    try:
        if access is None:
            outcome = run_starter_pipeline(
                project_path,
                env=_run_env(),
                python=sys.executable,
                timeout=STARTER_RUN_TIMEOUT_SECONDS,
                record=False,
            )
        else:
            outcome = record_starter_run(
                project_path,
                project_path / WRITER_WORKSPACE_RELPATH,
                env=_run_env(access),
                python=sys.executable,
                timeout=STARTER_RUN_TIMEOUT_SECONDS,
            )
    except Exception:  # noqa: BLE001 - creation never fails on the sample run
        logger.exception("Starter run failed for %s", project_path)
        return False
    if not outcome:
        logger.error(
            "Starter run failed for %s: %s\n%s",
            project_path,
            outcome.reason,
            outcome.output,
        )
        return False
    if access is None:
        logger.info(
            "Ran the starter unrecorded for %s (no project store)", project_path
        )
        return False
    logger.info("Recorded the starter run for %s", project_path)
    return True


# EOF
