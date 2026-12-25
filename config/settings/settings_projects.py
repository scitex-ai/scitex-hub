# -*- coding: utf-8 -*-
# File: config/settings/settings_projects.py
"""Project-level deployment switches (star-imported by settings_shared)."""

import os

from config._env import getenv_with_legacy_alias as _getenv_alias

# ── Project "Reset to initial state" (development aid) ──────────────────
# Operator, 2026-12-17: while developing, one button returns a project to its
# initial commit (as a NEW commit: history is kept), removes untracked app
# outputs and starts a fresh AI-pane conversation, so each check starts clean.
# OFF by default, so production never offers it; owner/staff only. Turn it on
# for a development deployment with SCITEX_HUB_PROJECT_RESET_ENABLED=true.
# See apps/infra/project_app/services/project_reset.py.
SCITEX_HUB_PROJECT_RESET_ENABLED = (
    _getenv_alias("SCITEX_HUB_PROJECT_RESET_ENABLED", "false") or "false"
).lower() in ("1", "true", "yes", "on")

# ── Project "Start over, keep my sources" ───────────────────────────────
# For the people who work in a project: takes away what the apps declare they
# made (scitex_sdk.made), keeps everything else, and can bring it back for 30
# days. OFF by default; the owner, or staff who can edit the project. Set it in
# every process (web, Celery worker and beat): they hold a project as "being
# worked on" for it. See apps/infra/project_app/services/start_over/.
SCITEX_HUB_PROJECT_START_OVER_ENABLED = (
    _getenv_alias("SCITEX_HUB_PROJECT_START_OVER_ENABLED", "false") or "false"
).lower() in ("1", "true", "yes", "on")

# ── Whether this server runs programs for people ────────────────────────
# Terminals and SciTeX Workspaces. OFF by default, and only this switch turns
# them on: an image, a scheduler or a broker that happens to be there does not.
# Set it for the web process and for the terminal broker alike. See
# apps/workspace/console_app/services/console_switch.py.
SCITEX_HUB_CONSOLE_ENABLED = (
    _getenv_alias("SCITEX_HUB_CONSOLE_ENABLED", "false") or "false"
).lower() in ("1", "true", "yes", "on")

# Terminals on people's own computers (projects with a remote connection): ssh
# from this server to theirs. A switch of its own, OFF by default as well.
SCITEX_HUB_REMOTE_TERMINALS_ENABLED = (
    _getenv_alias("SCITEX_HUB_REMOTE_TERMINALS_ENABLED", "false") or "false"
).lower() in ("1", "true", "yes", "on")

# ── Which official Apptainer image a project runs on ────────────────────
# Operator, 2026-12-22: every official image version is kept, never
# overwritten, and a project runs on the version that was latest when it was
# created (recorded in <project>/.scitex/agent/tools.yaml). This folder holds
# those versions, each a sandbox directory or a <version>.sif. Empty: the
# folder the shared image (SINGULARITY_IMAGE_PATH, a link such as
# current-sandbox whose target is the latest version) resolves into. See
# apps/infra/project_app/services/agent_environment.py.
SINGULARITY_IMAGE_PATH = (
    _getenv_alias("SCITEX_HUB_SINGULARITY_IMAGE_PATH", "")
    or "/app/singularity/current-sandbox"
)
SCITEX_HUB_IMAGE_VERSIONS_DIR = _getenv_alias("SCITEX_HUB_IMAGE_VERSIONS_DIR", "") or ""
# The same folder as the compute nodes see it (the shared link there is
# SCITEX_HUB_SLURM_CONTAINER_PATH). Empty, with the link at different paths:
# a Workspace can start on the shared image only. See
# apps/workspace/console_app/services/workspace_image.py.
SCITEX_HUB_SLURM_IMAGE_VERSIONS_DIR = (
    _getenv_alias("SCITEX_HUB_SLURM_IMAGE_VERSIONS_DIR", "") or ""
)

# ── How long a SciTeX tool run waits for the Workspace it starts ────────
# Operator ruling 2026-12-22 (uid 3403): an own project's SciTeX tools and
# Writer's full compile run only in the user's SciTeX Workspace; when it is
# stopped the run starts it and waits this long for it, then fails visibly.
# See apps/workspace/console_app/services/user_workspace.py.
SCITEX_HUB_WORKSPACE_START_TIMEOUT_SECONDS = int(
    _getenv_alias("SCITEX_HUB_WORKSPACE_START_TIMEOUT_SECONDS", "300") or "300"
)

# ── AI programs in a person's home ──────────────────────────────────────
# Whether the first login in a home downloads Node.js, Claude Code, Codex and
# Gemini. OFF by default: nothing is installed without a person's own command.
# See apps/workspace/console_app/views/terminal/ai_programs.py.
SCITEX_HUB_TERMINAL_INSTALLS_AI_PROGRAMS = (
    _getenv_alias("SCITEX_HUB_TERMINAL_INSTALLS_AI_PROGRAMS", "false") or "false"
).lower() in ("1", "true", "yes", "on")

# ── Pushes are checked for keys ─────────────────────────────────────────
# Whether the Git server asks the Hub about every push. The Gitea container
# reads the same variable (deployment/docker/common/gitea/start.sh). OFF by
# default. Here it only lets the Hub name the commits it has checked itself.
SCITEX_HUB_PUSH_CHECK_ENABLED = (
    _getenv_alias("SCITEX_HUB_PUSH_CHECK_ENABLED", "false") or "false"
).lower() in ("1", "true", "yes", "on")

# ── Virus scan of project files ─────────────────────────────────────────
# New and changed files go through our own ClamAV server; a file with a finding stays with the project's members and its
# owner is told. OFF by default. The server is host:port or a socket's path
# (the name scitex-security reads too). A file over the size limit is recorded
# as not scanned; keep the limit at or below clamd's StreamMaxLength (100M).
# Every ten minutes one run scans for at most RUN_SECONDS (240 at most, half of
# the task's own limit) and RUN_MB, and the next one goes on from there.
# See apps/infra/project_app/services/file_scan.py.
SCITEX_HUB_FILE_SCAN_ENABLED = (
    _getenv_alias("SCITEX_HUB_FILE_SCAN_ENABLED", "false") or "false"
).lower() in ("1", "true", "yes", "on")
SCITEX_SECURITY_CLAMD = os.environ.get("SCITEX_SECURITY_CLAMD", "").strip()
SCITEX_HUB_FILE_SCAN_MAX_MB = int(
    _getenv_alias("SCITEX_HUB_FILE_SCAN_MAX_MB", "100") or "100"
)
SCITEX_HUB_FILE_SCAN_RUN_SECONDS = min(
    240, int(_getenv_alias("SCITEX_HUB_FILE_SCAN_RUN_SECONDS", "60") or "60")
)
SCITEX_HUB_FILE_SCAN_RUN_MB = int(
    _getenv_alias("SCITEX_HUB_FILE_SCAN_RUN_MB", "1024") or "1024"
)
# A clean file is scanned again with new signatures: each project once in this
# many days, on its own day, within the same runs. 0: never.
SCITEX_HUB_FILE_SCAN_AGAIN_DAYS = int(
    _getenv_alias("SCITEX_HUB_FILE_SCAN_AGAIN_DAYS", "30") or "30"
)

# Apps whose pages people invited to a project with reading rights may open
# (apps_app.services.look_only), comma-separated registry names. Empty: none.
# Name an app only after its look-only test has passed.
LOOK_ONLY_APPS = tuple(
    name.strip()
    for name in (_getenv_alias("SCITEX_HUB_LOOK_ONLY_APPS", "") or "").split(",")
    if name.strip()
)
