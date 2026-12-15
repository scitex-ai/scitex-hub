#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Model signals that feed the Umami funnel (``project_created``, ``api_key_created``).

Signals, not view calls, because a project or key is created by several paths
(the new-project form, templates, imports, the signup auto-project, the API,
the CLI token flow); the row's creation is the one fact they all share.
Connected once by ``AccountsAppConfig.ready()``.
"""

from __future__ import annotations

import logging

from django.db.models.signals import post_save

from .funnel_events import API_KEY_CREATED, PROJECT_CREATED
from .umami_events import track

logger = logging.getLogger(__name__)


def on_project_saved(sender, instance, created, raw=False, **kwargs):
    """A new research project: ``first_project`` says whether it is the owner's first."""
    if not created or raw or getattr(instance, "is_home", False):
        return
    try:
        owner = getattr(instance, "owner", None)
        first = (
            owner is not None
            and sender.objects.filter(owner=owner, is_home=False).count() == 1
        )
        track(
            PROJECT_CREATED,
            {"first_project": first, "source": getattr(instance, "source", "")},
            user=owner,
        )
    except Exception:
        logger.exception("project_created not recorded")


def on_api_key_saved(sender, instance, created, raw=False, **kwargs):
    """A new API key: ``first_key`` says whether it is the account's first."""
    if not created or raw:
        return
    try:
        user = getattr(instance, "user", None)
        first = user is not None and sender.objects.filter(user=user).count() == 1
        track(API_KEY_CREATED, {"first_key": first}, user=user)
    except Exception:
        logger.exception("api_key_created not recorded")


def connect() -> None:
    from apps.infra.project_app.models import Project

    from .models import APIKey

    post_save.connect(
        on_project_saved, sender=Project, dispatch_uid="umami_funnel_project"
    )
    post_save.connect(
        on_api_key_saved, sender=APIKey, dispatch_uid="umami_funnel_api_key"
    )


# EOF
