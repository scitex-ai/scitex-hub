#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Whether a project has finished being created.

A /new/ creation saves the project row first and then, in the same request,
clones its repository, lays down the template, runs the starter analysis and
registers its claims (12 to 50 s on dev). The row is visible to every other
request from its first save: the project list, the picker and
``/apps/<app>/?project=<owner>/<slug>`` all reach it. Opening an app in that
window showed a half-made project -- Writer answered
``{"error": "Writer workspace is not available"}`` as the whole page, or
rendered the abstract before its claim values existed.

Readiness is decided here, where the project is made: the creation marks the
row ``preparing`` before its first save and clears it after its last step.
The starter run, the slowest step, now finishes after the redirect
(project_setup_background), so the row stays ``preparing`` past the response.
Apps reached in between get a short "Preparing your project" page that
continues by itself (``middleware_preparing``).
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.utils import timezone

logger = logging.getLogger(__name__)

#: A creation that has not finished after this long has died (a worker
#: restart mid-request); the project is then offered as it is rather than
#: kept behind the preparing page forever. The starter run alone may take
#: up to 180 s (first_project_samples.STARTER_RUN_TIMEOUT_SECONDS).
PREPARING_GIVES_UP_AFTER = timedelta(minutes=15)


def is_preparing(project) -> bool:
    """True while the project's creation is still running."""
    if project is None or not getattr(project, "preparing", False):
        return False
    created = getattr(project, "created_at", None)
    if created is not None and timezone.now() - created > PREPARING_GIVES_UP_AFTER:
        logger.warning(
            "Project %s has been preparing since %s; offering it as it is",
            getattr(project, "pk", None),
            created,
        )
        return False
    return True


def mark_ready(project) -> None:
    """Clear the marker once the creation's last step has finished."""
    if project is None or project.pk is None:
        return
    type(project).objects.filter(pk=project.pk).update(preparing=False)
    project.preparing = False


# EOF
