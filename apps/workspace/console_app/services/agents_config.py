#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2026-02-23"
# File: apps/console_app/services/agents_config.py

"""
Auto-generate AI tool configs for user projects.

- .agents/agents.json — unified config for agents CLI (github.com/ywatanabe1989/agents, fork of amtiYo/agents)
- AGENTS.md — single source of truth for all AI coding tools
- .mcp.json — Claude Code MCP server (direct fallback)
- ~/.claude/skills/ — Claude Code platform skills

All are auto-generated on terminal connect and are idempotent (no-op if exists).

None of these files carries a credential. They live inside the user's
project (and may be pushed with it), so on-site MCP auth gets its per-user
key from the terminal session's environment instead (see
``scitex_hub._mcp_tools.api.issue_onsite_credentials``).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

AGENTS_SCHEMA_VERSION = 3

# Generated per-user files that must never be committed with the project.
GITIGNORED_GENERATED_FILES = (
    ".agents/agents.json",
    ".agents/local.json",
    ".mcp.json",
)


#: Seconds one package's tools may take to load (scitex: 8). A package that
#: takes longer is missing for the whole session, which happens on a cold start.
MCP_PEER_TIMEOUT = "60"


def _credential_env_names() -> tuple[str, ...]:
    from scitex_hub._mcp_tools.api import (
        ONSITE_KEY_ENV,
        ONSITE_KEY_EPOCH_ENV,
        ONSITE_SECRET_ENV,
    )

    return (ONSITE_SECRET_ENV, ONSITE_KEY_ENV, ONSITE_KEY_EPOCH_ENV)


def _strip_credentials(node) -> bool:
    """Remove on-site credential env entries anywhere in a parsed config."""
    changed = False
    if isinstance(node, dict):
        for name in _credential_env_names():
            if name in node:
                del node[name]
                changed = True
        for value in node.values():
            changed = _strip_credentials(value) or changed
    elif isinstance(node, list):
        for value in node:
            changed = _strip_credentials(value) or changed
    return changed


def purge_credentials_from_config(path: str | Path) -> bool:
    """Rewrite a generated JSON config without any on-site credential.

    Configs written by earlier versions could carry the on-site secret in
    an ``env`` block. Returns True when the file was changed.
    """
    path = Path(path)
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return False
    if not _strip_credentials(data):
        return False
    path.write_text(json.dumps(data, indent=2) + "\n")
    logger.info("Removed on-site credentials from %s", path)
    return True


def _ensure_gitignored(project_path: Path) -> None:
    """Append the generated per-user files to the project's .gitignore."""
    gitignore = project_path / ".gitignore"
    content = gitignore.read_text() if gitignore.exists() else ""
    present = {line.strip() for line in content.splitlines()}
    missing = [f for f in GITIGNORED_GENERATED_FILES if f not in present]
    if not missing:
        return
    block = "# Generated per-user AI agent config (do not commit)\n"
    block += "".join(f"{f}\n" for f in missing)
    if content and not content.endswith("\n"):
        content += "\n"
    gitignore.write_text(content + ("\n" if content else "") + block)


def _build_agents_json(
    mcp_env: dict[str, str] | None = None, username: str = ""
) -> dict:
    """Build the .agents/agents.json content.

    Uses local stdio transport (``scitex mcp start``) which works inside the
    Apptainer container without network access or API tokens.
    """
    env = dict(mcp_env or mcp_group_env())

    # Disable local capture inside containers (no X11 display);
    # agents use cloud_on_site_capture_page instead (via CLOUD group)
    env["SCITEX_MCP_USE_CAPTURE"] = "0"
    env["SCITEX_MCP_PEER_TIMEOUT"] = MCP_PEER_TIMEOUT

    # On-site MCP settings (non-secret; the key comes from the session env)
    from scitex_hub._mcp_tools.api import get_on_site_env

    env.update(get_on_site_env(username=username))

    return {
        "schemaVersion": AGENTS_SCHEMA_VERSION,
        "instructions": {"path": "AGENTS.md"},
        "integrations": {
            "enabled": ["claude", "codex", "gemini", "cursor", "copilot_vscode"],
            "options": {
                "cursorAutoApprove": False,
                "antigravityGlobalSync": False,
            },
        },
        "syncMode": "source-only",
        "mcp": {
            "servers": {
                "scitex": {
                    "label": "SciTeX Platform",
                    "description": "SciTeX scientific research platform — 145+ MCP tools for plotting, statistics, literature, writing, and more",
                    "transport": "stdio",
                    "command": "/usr/local/bin/scitex",
                    "args": ["mcp", "start"],
                    "env": env,
                    "enabled": True,
                },
            }
        },
        "lastSync": None,
    }


def _build_local_json() -> dict:
    """Build .agents/local.json (placeholder, no secrets needed for stdio)."""
    return {}


def _build_agents_md(project_name: str) -> str:
    """Build AGENTS.md — unified instructions for all AI coding tools.

    This is the single source of truth read by Claude Code, Codex, Gemini,
    and any tool that respects agents.json ``instructions.path``.

    Uses the skills registry to dynamically list installed app modules
    and their capabilities, so the content stays up-to-date as apps
    are added or removed.
    """
    parts = [
        f"# {project_name}\n",
        "SciTeX Hub project with access to 145+ MCP tools.\n",
        "## Platform\n",
        "You are running inside an Apptainer container on SciTeX Hub — a browser-based",
        "scientific research platform. Python 3.11 and the `scitex` package are pre-installed.",
        "The MCP server is connected.\n",
    ]

    # Dynamic module listing from skills registry
    try:
        from apps.infra.llm_app.skills.registry import build_aggregated_context

        ctx = build_aggregated_context()
        if ctx:
            parts.append(ctx)
    except Exception:
        parts.append("## Web App Modules\n")
        parts.append("Run `/skills` in Claude Code to see available modules.\n")

    parts.extend(
        [
            "## Usage\n",
            "```python",
            "import scitex as stx\n",
            "@stx.session",
            "def main(plt=stx.INJECTED, logger=stx.INJECTED):",
            '    stx.io.save(data, "results.csv")',
            "    return 0",
            "```\n",
            "## MCP Tools\n",
            "The `scitex` MCP server provides 145+ tools.",
            "Run `agents sync` to push this config to your AI coding tool.",
            "Run `/mcp` in Claude Code to list all available tools.",
            "`stx-show <file>` in terminal displays images/plots in the browser.\n",
        ]
    )

    return "\n".join(parts)


def ensure_agents_config(
    project_path: str | Path,
    project_name: str = "SciTeX Project",
    mcp_env: dict[str, str] | None = None,
    force: bool = False,
    username: str = "",
) -> bool:
    """
    Create .agents/ config if missing, with local stdio MCP server.

    Args:
        force: If True, regenerate agents.json even if it exists.

    Returns True if files were created, False if already existed.
    """
    project_path = Path(project_path)
    agents_dir = project_path / ".agents"
    config_file = agents_dir / "agents.json"

    if config_file.exists() and not force:
        purge_credentials_from_config(config_file)
        _ensure_gitignored(project_path)
        return False

    try:
        agents_dir.mkdir(parents=True, exist_ok=True)

        # agents.json — stdio MCP server config
        config_file.write_text(
            json.dumps(_build_agents_json(mcp_env, username=username), indent=2) + "\n"
        )

        # local.json — needed by agents CLI (even if empty)
        local_file = agents_dir / "local.json"
        if not local_file.exists():
            local_file.write_text(json.dumps(_build_local_json(), indent=2) + "\n")

        # AGENTS.md — project description for AI tools
        agents_md = project_path / "AGENTS.md"
        if not agents_md.exists():
            agents_md.write_text(_build_agents_md(project_name))

        # Keep the generated per-user files out of the project's history
        _ensure_gitignored(project_path)

        logger.info("Created .agents/ config for project at %s", project_path)
        return True

    except Exception:
        logger.exception("Failed to create .agents/ config at %s", project_path)
        return False


# ---------------------------------------------------------------------------
# Claude Code config (.claude/)
# ---------------------------------------------------------------------------

# Default MCP tool groups — all enabled
DEFAULT_MCP_GROUPS = [
    "PLT",
    "STATS",
    "SCHOLAR",
    "WRITER",
    "CLEW",
    "AUDIO",
    "DIAGRAM",
    "CAPTURE",
    "INTROSPECT",
    "TEMPLATE",
    "PROJECT",
    "DATASET",
    "DEV",
    "LINTER",
    "SOCIAL",
    "UI",
    "USAGE",
]


#: The namespaces of ``scitex mcp start`` a switch covers beyond its own name: the
#: figure tools are FigRecipe's.
MCP_NAMESPACES = {"PLT": ("PLT", "FIGRECIPE")}


def mcp_group_env(preferences: dict | None = None) -> dict[str, str]:
    """``SCITEX_MCP_USE_<NAMESPACE>`` of every group, as the user switched it.

    ``scitex mcp start`` mounts what is not ``0``, so a group that is off has to be
    named: it was only left out, and stayed on.
    """
    chosen = preferences or {}
    return {
        f"SCITEX_MCP_USE_{namespace}": "0" if chosen.get(group) is False else "1"
        for group in DEFAULT_MCP_GROUPS
        for namespace in MCP_NAMESPACES.get(group, (group,))
    }


def _build_mcp_json(mcp_env: dict[str, str] | None = None, username: str = "") -> dict:
    """Build project-level .mcp.json for Claude Code.

    Claude Code reads MCP servers from ``.mcp.json`` (project-level) or
    ``~/.claude.json`` (user-level).  We use project-level to keep it clean.
    """
    env = dict(mcp_env or mcp_group_env())

    # Disable local capture inside containers (no X11 display);
    # agents use cloud_on_site_capture_page instead (via CLOUD group)
    env["SCITEX_MCP_USE_CAPTURE"] = "0"
    env["SCITEX_MCP_PEER_TIMEOUT"] = MCP_PEER_TIMEOUT

    # On-site MCP settings (non-secret; the key comes from the session env)
    from scitex_hub._mcp_tools.api import get_on_site_env

    env.update(get_on_site_env(username=username))

    return {
        "mcpServers": {
            "scitex": {
                "command": "/usr/local/bin/scitex",
                "args": ["mcp", "start"],
                "env": env,
            },
        }
    }


def _build_claude_skill() -> str:
    """Build Claude Code skill from the registered app skills.

    Raises on failure — no silent fallback to a minimal stub.
    """
    from apps.infra.llm_app.skills.export import export_claude_skill

    skill = export_claude_skill()
    if not skill or len(skill) < 200:
        logger.warning(
            "export_claude_skill() returned unexpectedly short content (%d chars). "
            "Skills may not be registered yet. Check apps/*/skill.py.",
            len(skill) if skill else 0,
        )
    return skill


def ensure_claude_config(
    user_data_dir: str | Path,
    project_path: str | Path | None = None,
    project_name: str = "SciTeX Project",
    mcp_env: dict[str, str] | None = None,
    force: bool = False,
    username: str = "",
) -> bool:
    """
    Create Claude Code config if missing.

    Sets up:
    - <project>/.mcp.json — MCP server definition (project-level, clean)
    - ~/.claude/skills/scitex-hub/SKILL.md — platform skills

    AGENTS.md is now the single source of truth for project instructions
    (shared by Claude, Codex, Gemini). No separate CLAUDE.md is generated.
    The .mcp.json is a direct fallback so Claude Code works immediately.

    Args:
        force: If True, regenerate even if files exist.

    Returns True if files were created/updated, False if already existed.
    """
    user_data_dir = Path(user_data_dir)
    created = False

    try:
        # ~/.claude/skills/scitex-hub/SKILL.md — compiled skills
        claude_dir = user_data_dir / ".claude"
        skill_file = claude_dir / "skills" / "scitex-hub" / "SKILL.md"
        if not skill_file.exists() or force:
            skill_file.parent.mkdir(parents=True, exist_ok=True)
            skill_file.write_text(_build_claude_skill())
            created = True

        # Project-level .mcp.json — Claude Code reads MCP servers from here
        if project_path:
            project_path = Path(project_path)
            mcp_json = project_path / ".mcp.json"
            if mcp_json.exists() and not force:
                purge_credentials_from_config(mcp_json)
            if not mcp_json.exists() or force:
                mcp_json.write_text(
                    json.dumps(_build_mcp_json(mcp_env, username=username), indent=2)
                    + "\n"
                )
                created = True

        if created:
            logger.info("Created Claude Code config at %s", user_data_dir)
        return created

    except Exception:
        logger.exception("Failed to create Claude Code config at %s", user_data_dir)
        return False


# EOF
