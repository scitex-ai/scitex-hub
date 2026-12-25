#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: src/scitex_hub/_cli/_project_files.py
"""``scitex-hub project files``: a project's files (the Hub's ``hub.files.*``).

The same operations as the web file tree and the hosted MCP tools
(``hub_files_*``), over ``/api/v1/hub/files``. Thin wrappers over
:mod:`scitex_hub.project._files`.
"""

from __future__ import annotations

import sys
from pathlib import Path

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

_REF = click.argument("ref")
_PATH = click.argument("path")


def _fail(exc, json_output=False):
    from .project import _fail as fail

    fail(exc, json_output)


def _text(content, from_file):
    """The text given as ``--content`` or read from ``--from-file`` (``-`` = stdin)."""
    if content is not None and from_file is not None:
        raise click.UsageError("give --content or --from-file, not both")
    if from_file is None:
        return content
    if from_file == "-":
        return sys.stdin.read()
    return Path(from_file).read_text(encoding="utf-8")


_CONTENT = click.option("--content", default=None, help="The file's UTF-8 text")
_FROM_FILE = click.option(
    "--from-file",
    default=None,
    metavar="LOCAL",
    help="Read the text from this local file ('-' for stdin)",
)


@click.group("files")
def files():
    """A project's files: list, get, create, update, delete, move, copy.

    REF is owner/slug, your own slug, or prj_<uid>; PATH is project-relative.
    Writes need write access to the project.

    \b
    Example:
        scitex-hub project files list my-research
        scitex-hub project files list my-research data --recursive --json
        scitex-hub project files create my-research notes/todo.md --content "- read"
        scitex-hub project files create my-research figures --directory
        scitex-hub project files update my-research notes/todo.md --from-file todo.md
        scitex-hub project files move my-research notes/todo.md notes/done.md
        scitex-hub project files copy my-research data/raw.csv data/raw-backup.csv
        scitex-hub project files delete my-research notes/done.md --yes
        scitex-hub project files grade my-research sources/interviews confidential
    """


@files.command("list")
@_REF
@click.argument("prefix", required=False)
@click.option("-r", "--recursive", is_flag=True, help="Include subdirectories")
@click.option("--limit", type=int, default=None, help="At most this many")
@json_flag()
def files_list(ref, prefix, recursive, limit, json_output):
    """List a project directory (PREFIX, default the root)."""
    from scitex_hub.project import file_list

    try:
        entries = file_list(ref, prefix=prefix, recursive=recursive, limit=limit)
    except (RuntimeError, ValueError) as e:
        _fail(e, json_output)
    if json_output:
        emit_json({"success": True, "files": entries})
        return
    if not entries:
        console.warning("[yellow]No files.[/yellow]")
        return
    table = Table(title=f"{ref}/{prefix or ''}")
    table.add_column("Path", style="cyan")
    table.add_column("Kind")
    table.add_column("Size", justify="right")
    table.add_column("Modified")
    for entry in entries:
        table.add_row(
            entry.get("path", ""),
            entry.get("kind", ""),
            str(entry.get("size_bytes") or ""),
            str(entry.get("updated_at", ""))[:19],
        )
    console.info(table)


@files.command("get")
@_REF
@_PATH
@json_flag()
def files_get(ref, path, json_output):
    """Show a file's metadata and a 15-minute signed download URL."""
    from scitex_hub.project import file_get

    try:
        meta = file_get(ref, path)
    except (RuntimeError, ValueError) as e:
        _fail(e, json_output)
    if json_output:
        emit_json({"success": True, "file": meta})
        return
    for key in ("path", "kind", "size_bytes", "updated_at", "download_url"):
        if key in meta:
            console.info(f"{key}: {meta[key]}")


@files.command("create")
@_REF
@_PATH
@_CONTENT
@_FROM_FILE
@click.option("--directory", is_flag=True, help="Create a folder instead of a file")
@mutating_flags()
def files_create(ref, path, content, from_file, directory, dry_run, yes):
    """Create a file (optionally with text) or a folder; refused if PATH exists."""
    text = _text(content, from_file)
    kind = "folder" if directory else "file"
    if dry_run:
        print_dry_run(f"create {kind} '{path}' in project '{ref}'")
        return
    from scitex_hub.project import file_create

    try:
        file_create(ref, path, content=text, directory=directory)
    except (RuntimeError, ValueError) as e:
        _fail(e)
    console.success(f"[green]Created {kind}: {path}[/green]")


@files.command("update")
@_REF
@_PATH
@_CONTENT
@_FROM_FILE
@mutating_flags()
def files_update(ref, path, content, from_file, dry_run, yes):
    """Replace an existing file's content with UTF-8 text."""
    text = _text(content, from_file)
    if text is None:
        raise click.UsageError("give the new text with --content or --from-file")
    if dry_run:
        print_dry_run(f"replace '{path}' in project '{ref}' ({len(text)} characters)")
        return
    from scitex_hub.project import file_update

    try:
        file_update(ref, path, text)
    except (RuntimeError, ValueError) as e:
        _fail(e)
    console.success(f"[green]Updated: {path}[/green]")


@files.command("delete")
@_REF
@_PATH
@mutating_flags()
def files_delete(ref, path, dry_run, yes):
    """Delete a file, or a folder with everything in it.

    Destructive: requires --yes/-y without a terminal and prompts otherwise.
    """
    action = f"delete '{path}' from project '{ref}'"
    if dry_run:
        print_dry_run(action)
        return
    if not yes and not sys.stdin.isatty():
        click.echo(
            f"error: pass --yes/-y to confirm destructive action: {action}", err=True
        )
        sys.exit(2)
    confirm_or_abort(f"Delete '{path}' from '{ref}'?", yes=yes)
    from scitex_hub.project import file_delete

    try:
        file_delete(ref, path)
    except (RuntimeError, ValueError) as e:
        _fail(e)
    console.success(f"[green]Deleted: {path}[/green]")


def _relocate(verb, ref, path, to_path, dry_run):
    if dry_run:
        print_dry_run(f"{verb} '{path}' -> '{to_path}' in project '{ref}'")
        return
    from scitex_hub import project as api

    try:
        getattr(api, f"file_{verb}")(ref, path, to_path)
    except (RuntimeError, ValueError) as e:
        _fail(e)
    console.success(f"[green]{verb.capitalize()}d: {path} -> {to_path}[/green]")


@files.command("move")
@_REF
@_PATH
@click.argument("to_path")
@mutating_flags()
def files_move(ref, path, to_path, dry_run, yes):
    """Move or rename a file or folder; refused if TO_PATH exists."""
    _relocate("move", ref, path, to_path, dry_run)


@files.command("copy")
@_REF
@_PATH
@click.argument("to_path")
@mutating_flags()
def files_copy(ref, path, to_path, dry_run, yes):
    """Copy a file or folder; refused if TO_PATH exists."""
    _relocate("copy", ref, path, to_path, dry_run)


@files.command("grade")
@_REF
@_PATH
@click.argument("grade", metavar="GRADE")
@mutating_flags()
def files_grade(ref, path, grade, dry_run, yes):
    """Set which AI may receive a file or folder.

    GRADE is a level of that Hub: public < internal < confidential, unless the
    Hub has its own. The Hub refuses any other and lists its levels.

    Written into the project's .scitex/grades.yaml; for a folder, it grades
    everything inside it.
    """
    if dry_run:
        print_dry_run(f"grade '{path}' as {grade} in project '{ref}'")
        return
    from scitex_hub.project import file_grade

    try:
        file_grade(ref, path, grade)
    except (RuntimeError, ValueError) as e:
        _fail(e)
    console.success(f"[green]Graded {path}: {grade}[/green]")


# EOF
