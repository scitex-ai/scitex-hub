#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DevAppRunner — executes dev app context builders in their author's Workspace.

Prevents dev app backend code from running inside the Django process.
Uses JSON stdin/stdout protocol with run_dev_context.py as the sandboxed runner.

The only place is the author's running SLURM allocation; there is no other.
A unique public helper is staged exclusively beside the app's views.py and removed only
while its file identity still belongs to this call.
"""

from __future__ import annotations

import json
import logging
import os
import stat
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Optional

from django.conf import settings
from django.utils.translation import gettext


logger = logging.getLogger(__name__)

# Path to the runner script (inside Django container, copied to project dir at runtime)
_RUNNER_SCRIPT = Path(__file__).parent.parent / "scripts" / "run_dev_context.py"


class WorkspaceNotRunning(Exception):
    """The app's program has no place to run; the text is for the user."""


@contextmanager
def _owned_runner_file(project_dir: Path):
    """Stage public helper code exclusively; never overwrite project content."""
    content = _RUNNER_SCRIPT.read_text(encoding="utf-8")
    fd, filename = tempfile.mkstemp(
        prefix=".scitex_run_dev_context-", suffix=".py", dir=project_dir
    )
    path = Path(filename)
    identity = os.fstat(fd)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            # This public static script must be readable by the runtime UID.
            # Credentials and request data travel only through stdin.
            os.fchmod(stream.fileno(), 0o644)
        yield path
    finally:
        try:
            current = path.lstat()
            if stat.S_ISREG(current.st_mode) and (current.st_dev, current.st_ino) == (
                identity.st_dev,
                identity.st_ino,
            ):
                path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            logger.warning("[DevAppRunner] owned helper cleanup unavailable")


def values_for(request, app) -> Dict[str, Any]:
    """The values the program of *app* returns for its page.

    The program is run for its author only, in the author's own workspace. For
    anybody else it would run a stranger's code beside the viewer's files, with
    the viewer's name on it.
    """
    install = app.install
    if install is None or install.source_owner != request.user.username:
        return {}
    from apps.infra.project_app.services.project_utils import get_current_project

    project = get_current_project(request)
    return run_dev_context(
        dev_install=install,
        username=request.user.username,
        project_id=project.id if project else None,
        project_slug=project.slug if project else "",
        get_params=dict(request.GET),
    )


def run_dev_context(
    dev_install,
    username: str,
    project_id: Optional[int],
    project_slug: str,
    get_params: Optional[Dict[str, str]] = None,
    timeout: int = 10,
) -> Dict[str, Any]:
    """
    Run the context builder (``views.py``) of the user's own app in their Workspace.

    Never in the Hub's container: without a running Workspace it raises
    :class:`WorkspaceNotRunning`. A unique runtime-readable helper is staged
    beside ``views.py``. Request metadata and credentials use a JSON stdin
    envelope, never argv.

    Args:
        dev_install: DevInstallation model instance; its source belongs to *username*.
        username: Authenticated user's username.
        project_id: Current project ID (can be None).
        project_slug: Current project slug.
        get_params: GET query parameters dict.
        timeout: Max seconds to wait for context builder.

    Returns:
        Dict of values for the page (empty on error, or without a program).
    """
    from apps.workspace.apps_app.services.dev_app_loader import (
        app_package_dir,
        resolve_dev_project_dir,
    )
    from apps.workspace.console_app.services.apptainer_runner import allocation_cmd
    from apps.workspace.console_app.services.console_switch import console_enabled
    from apps.workspace.console_app.services.terminal_broker.allocation import (
        Allocation,
    )
    from apps.workspace.console_app.services.workspace_activity import tool_run

    if dev_install.source_owner != username:
        raise PermissionError("an app's program runs for its author only")
    project_dir = resolve_dev_project_dir(
        dev_install.source_owner, dev_install.source_repo
    )
    if not project_dir:
        logger.warning("[DevAppRunner] project directory unavailable")
        return {}
    app_dir = app_package_dir(project_dir)
    if not (app_dir / "views.py").is_file():
        return {}
    job_ids = Allocation.find_existing_jobs(username)
    if not job_ids:
        raise WorkspaceNotRunning(
            gettext("This app needs your workspace. Start your workspace first.")
            if console_enabled()
            else gettext(
                "This server does not offer SciTeX Workspaces yet. "
                "Your files are safe and all other pages work."
            )
        )

    payload = {
        "function": _function_name(dev_install, project_dir, app_dir),
        "username": username,
        "project_id": project_id,
        "project_slug": project_slug,
        "get_params": get_params or {},
    }
    app_env = {
        "SCITEX_CURRENT_APP": dev_install.module_name,
        "SCITEX_API_TOKEN": _generate_api_token(username),
        "SCITEX_API_URL": os.environ.get("SCITEX_API_URL")
        or getattr(settings, "SITE_URL", ""),
    }

    try:
        with _owned_runner_file(app_dir) as runner_dest:
            # Only framework-owned executable/script names enter argv. Dynamic
            # metadata and credentials are initialized inside the sandbox.
            staged = runner_dest.relative_to(project_dir)
            cmd = allocation_cmd(
                username,
                lambda root: ["python", f"{root}/{staged}"],
                project_dir,
                job_ids[0],
            )
            start = time.time()
            with tool_run(job_ids[0], timeout=timeout):
                proc = subprocess.run(
                    cmd,
                    input=json.dumps({"payload": payload, "app_env": app_env}),
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
            elapsed = time.time() - start
            if proc.returncode != 0:
                logger.warning(
                    "[DevAppRunner] runner exited %d in %.1fs",
                    proc.returncode,
                    elapsed,
                )
                return {}
            output = proc.stdout.strip()
            if not output:
                return {}
            result = json.loads(output)
            if not result.get("success"):
                logger.warning("[DevAppRunner] context builder returned an error")
                return {}
            return result.get("context") or {}
    except subprocess.TimeoutExpired:
        logger.warning("[DevAppRunner] context builder timed out")
        return {}
    except FileNotFoundError:
        logger.error("[DevAppRunner] sandbox runtime or helper unavailable")
        return {}
    except Exception:
        logger.error("[DevAppRunner] context builder failed")
        return {}


def _generate_api_token(username: str) -> str:
    """Generate a short-lived JWT for SDK access from Apptainer."""
    try:
        from django.contrib.auth import get_user_model
        from rest_framework_simplejwt.tokens import RefreshToken

        User = get_user_model()
        user = User.objects.get(username=username)
        return str(RefreshToken.for_user(user).access_token)
    except Exception:
        logger.warning("[DevAppRunner] API token generation unavailable")
        return ""


def _function_name(dev_install, project_dir: Path, app_dir: Path) -> str:
    """The app's context builder: ``build_<package>_context``, as the starter of
    ``scitex-sdk`` names it; an app without a package folder has its
    repository's name."""
    name = app_dir.name if app_dir != project_dir else dev_install.source_repo
    return f"build_{name.replace('-', '_').replace(' ', '_').lower()}_context"


# EOF
