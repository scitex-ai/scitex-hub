"""Deployment checks for compute configuration (scitex-hub#1224).

An example value copied from ``.env.example`` (``/path/to/...``) must never
reach a deployment silently: the legacy terminal then fails only when a user
opens it. ``manage.py check --deploy`` (the release pre-checks) refuses it.
An UNSET value is fine: it means "not configured" and the terminal says so.
"""

from __future__ import annotations

import os

from django.core.checks import Error, Tags, register

from .views.terminal._runtime_preflight import (
    TerminalConfigurationError,
    validate_terminal_host_paths,
)

NAMES = ("SCITEX_HUB_SLURM_CONTAINER_PATH", "SCITEX_HUB_SLURM_USER_DATA_ROOT")


@register(Tags.compatibility, deploy=True)
def compute_paths_are_real(app_configs=None, **kwargs):
    errors = []
    for name in NAMES:
        value = os.environ.get(name)
        if value is None:
            continue
        try:
            validate_terminal_host_paths(value, "/configured")
        except TerminalConfigurationError:
            errors.append(
                Error(
                    f"{name} holds a placeholder or unusable path ({value!r})",
                    hint="Unset it, or set the real path on this host.",
                    id="console_app.E001",
                )
            )
    return errors
