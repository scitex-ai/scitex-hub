#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: src/scitex_hub/_cli/project.py
"""Project CRUD CLI commands (the Hub's v1 API, ``/api/v1/hub/projects``)."""

import os
import sys

import click
from rich.table import Table

from scitex_hub._logging import get_console

from ._flags import (
    confirm_or_abort,
    emit_json,
    json_flag,
    mutating_flags,
    print_dry_run,
)

console = get_console(__name__)


@click.group()
@click.option(
    "--url",
    default=None,
    help=(
        "SciTeX Hub server URL (default: $SCITEX_HUB_URL, config hub.url, "
        "or https://scitex.ai)"
    ),
)
def project(url):
    """Manage SciTeX Hub projects.

    Authenticates with an API key: $SCITEX_HUB_TOKEN, the token cached by
    `scitex-hub auth login`, or $SCITEX_API_KEY.

    \b
    Example:
        scitex-hub project list
        scitex-hub project list --json
        scitex-hub project get my-research
        scitex-hub project create my-research --description "Paper on X"
        scitex-hub project create my-research --dry-run
        scitex-hub project update my-research --visibility public --yes
        scitex-hub project delete my-research --yes
        scitex-hub project files list my-research
        scitex-hub project --url https://scitex.ai list
    """
    if url:
        from .._config._url import HUB_URL_ENV

        os.environ[HUB_URL_ENV] = url.rstrip("/")


def _fail(exc, json_output=False):
    """Print a refusal readably (or as JSON) and exit 1."""
    from .._v1 import HubApiError

    if json_output:
        payload = (
            exc.as_dict()
            if isinstance(exc, HubApiError)
            else {"success": False, "error": str(exc)}
        )
        emit_json(payload)
    else:
        console.error(f"[red]Error:[/red] {exc}")
    raise SystemExit(1)


@project.command("list")
@click.option("-q", "--query", default=None, help="Only names containing this")
@click.option(
    "--limit", type=int, default=None, help="At most this many (default: all)"
)
@json_flag()
def project_list(query, limit, json_output):
    """List your projects (owned or shared with you).

    \b
    Example:
        scitex-hub project list
        scitex-hub project list --json
        scitex-hub project list -q eeg --limit 10
    """
    from scitex_hub.project import project_list as _list

    try:
        projects = _list(q=query, limit=limit)
    except (RuntimeError, ValueError) as e:
        _fail(e, json_output)

    if json_output:
        emit_json({"success": True, "projects": projects})
        return

    if not projects:
        console.warning("[yellow]No projects found.[/yellow]")
        return

    table = Table(title="Projects")
    table.add_column("Project", style="cyan")
    table.add_column("Visibility")
    table.add_column("Role")
    table.add_column("Description")
    table.add_column("Updated")
    for p in projects:
        table.add_row(
            p.get("handle", p.get("name", "")),
            p.get("visibility", ""),
            p.get("role", ""),
            p.get("description", ""),
            str(p.get("updated_at", ""))[:10],
        )
    console.info(table)


@project.command("get")
@click.argument("ref")
@json_flag()
def project_get(ref, json_output):
    """Show one project (owner/slug, your own slug, or prj_<uid>).

    \b
    Example:
        scitex-hub project get my-research
        scitex-hub project get alice/eeg --json
    """
    from scitex_hub.project import project_get as _get

    try:
        p = _get(ref)
    except (RuntimeError, ValueError) as e:
        _fail(e, json_output)
    if json_output:
        emit_json({"success": True, "project": p})
        return
    for key in ("handle", "uid", "name", "visibility", "role", "description"):
        console.info(f"{key + ':':<12} {p.get(key, '')}")
    console.info(f"{'web:':<12} {p.get('web_url', '')}")
    clone = p.get("clone_urls") or {}
    if clone.get("https"):
        console.info(f"{'clone:':<12} {clone['https']}")


def _exit_on_invalid_name(name):
    """Refuse a name that is not a repository name before any server call."""
    from scitex_hub.project import suggest_project_name, validate_project_name

    valid, error = validate_project_name(name)
    if not valid:
        console.error(f"[red]Error: {error}[/red]")
        console.error(f"Try: {suggest_project_name(name)}")
        raise SystemExit(2)


@project.command("create")
@click.argument("name")
@click.option("-d", "--description", default="", help="Project description")
@click.option(
    "--visibility",
    type=click.Choice(["private", "public"]),
    default="private",
    show_default=True,
)
@click.option(
    "-t",
    "--template",
    default=None,
    hidden=True,
    help="Not available through the API (the project starts empty).",
)
@json_flag()
@mutating_flags()
def project_create(name, description, visibility, template, json_output, dry_run, yes):
    """Create a new project (empty; owned by you).

    \b
    Example:
        scitex-hub project create my-research
        scitex-hub project create my-research --description "Paper on X"
        scitex-hub project create my-research --visibility public --yes
        scitex-hub project create my-research --dry-run
    """
    _exit_on_invalid_name(name)
    if template:
        _fail(
            ValueError(
                "--template is not available through the API; the project is "
                "created empty (choose a template on the web page instead)"
            ),
            json_output,
        )
    if dry_run:
        print_dry_run(
            f"create project '{name}' (visibility={visibility}, "
            f"description={description!r})"
        )
        return

    confirm_or_abort(f"Create project '{name}'?", yes=yes, dry_run=dry_run)

    from scitex_hub.project import project_create as _create

    try:
        p = _create(name, description=description, visibility=visibility)
    except (RuntimeError, ValueError) as e:
        _fail(e, json_output)
    if json_output:
        emit_json({"success": True, "project": p})
        return
    console.success(f"[green]Created project: {p.get('handle', name)}[/green]")
    if p.get("web_url"):
        from .._config._url import hub_url

        console.info(f"Open: {hub_url()}{p['web_url']}")


@project.command("update")
@click.argument("ref")
@click.option("-d", "--description", default=None, help="New description")
@click.option("--visibility", type=click.Choice(["private", "public"]), default=None)
@mutating_flags()
def project_update(ref, description, visibility, dry_run, yes):
    """Change a project's description or visibility.

    \b
    Example:
        scitex-hub project update my-research --description "Paper on Y" --yes
        scitex-hub project update my-research --visibility public --yes
        scitex-hub project update my-research --visibility private --dry-run
    """
    if description is None and visibility is None:
        console.error("[red]Error:[/red] pass --description and/or --visibility")
        raise SystemExit(2)
    if dry_run:
        print_dry_run(
            f"update project '{ref}' (description={description!r}, "
            f"visibility={visibility})"
        )
        return
    confirm_or_abort(f"Update project '{ref}'?", yes=yes, dry_run=dry_run)

    from scitex_hub.project import project_update as _update

    try:
        p = _update(ref, description=description, visibility=visibility)
    except (RuntimeError, ValueError) as e:
        _fail(e)
    console.success(f"[green]Updated project: {p.get('handle', ref)}[/green]")


@project.command("delete")
@click.argument("ref")
@mutating_flags()
def project_delete(ref, dry_run, yes):
    """Delete a project you own (owner/slug, your own slug, or prj_<uid>).

    Destructive — requires --yes/-y in non-interactive contexts (no TTY)
    and prompts otherwise.

    \b
    Example:
        scitex-hub project delete my-research --yes
        scitex-hub project delete my-research --dry-run
    """
    if dry_run:
        print_dry_run(f"delete project '{ref}'")
        return

    if not yes and not sys.stdin.isatty():
        click.echo(
            f"error: pass --yes/-y to confirm destructive action: delete project '{ref}'",
            err=True,
        )
        sys.exit(2)

    confirm_or_abort(
        f"Delete project '{ref}'? This is irreversible.",
        yes=yes,
        dry_run=dry_run,
    )

    from scitex_hub.project import project_delete as _delete

    try:
        _delete(ref)
    except (RuntimeError, ValueError) as e:
        _fail(e)
    console.success(f"[green]Deleted project: {ref}[/green]")


@project.command("rename")
@click.argument("slug")
@click.argument("new_name")
@mutating_flags()
def project_rename(slug, new_name, dry_run, yes):
    """Rename a project: its URL, Git repository and folder (old URL redirects).

    \b
    Example:
        scitex-hub project rename my-research new-research-name
        scitex-hub project rename my-research new-name --dry-run
    """
    _exit_on_invalid_name(new_name)
    if dry_run:
        print_dry_run(f"rename project '{slug}' -> '{new_name}'")
        return

    from scitex_hub.project import project_rename as _rename

    try:
        renamed = _rename(slug, new_name)
    except (RuntimeError, ValueError) as e:
        _fail(e)
    console.success(f"[green]Renamed project: {slug} -> {renamed['handle']}[/green]")


from ._project_files import files  # noqa: E402  (registers under `project`)

project.add_command(files)


# EOF
