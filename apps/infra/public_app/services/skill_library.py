"""The skills of the public packages: to read, as plain text, and as one file.

Built on ``installed_skill_docs``, which admits an exact owner, namespace and
name before anything is read. Only public packages are served; the files of a
download are the ones the installed package shipped, never what else lies in
its folder.
"""

from __future__ import annotations

import io
import re
import zipfile
from importlib import metadata
from pathlib import Path
from posixpath import dirname, join, normpath
from urllib.parse import quote, unquote, urlsplit

from .installed_skill_docs import (
    _keep,
    installed_skill_guides,
    is_hidden_file,
    is_public_package,
    read_installed_skill,
)

ROOT = "/docs/skills/"
#: The first page of a skill.
FIRST = "SKILL"
_FOLDER_PAGES = {FIRST, "README", "INDEX", "00_index", "index"}
_SHORT_WORDS = {"api", "apis", "cli", "mcp", "ui", "pdf", "csv", "sdk", "ci", "url"}


# ---------------------------------------------------------------- addresses
def page_path(owner: str, namespace: str, name: str) -> str:
    """The page of one text; a folder in its name stays a folder."""
    return f"{skill_root(owner, namespace)}/{quote(name, safe='/')}/"


def text_path(owner: str, namespace: str, name: str) -> str:
    """The same text as plain Markdown."""
    return page_path(owner, namespace, name)[:-1] + ".md"


def skill_root(owner: str, namespace: str) -> str:
    return f"{ROOT}{quote(owner, safe='')}/{quote(namespace, safe='')}"


# ------------------------------------------------------------------ listing
def _title(name: str) -> str:
    """``03_interface/04_cli-reference`` -> ``CLI reference``."""
    last = name.rsplit("/", 1)[-1]
    if last in _FOLDER_PAGES:
        return "Overview"
    words = re.sub(r"^\d+[a-z]?[_-]+", "", last).replace("_", " ").replace("-", " ")
    words = " ".join(
        w.upper() if w.lower() in _SHORT_WORDS else w for w in words.split()
    )
    return words[:1].upper() + words[1:]


def _order(name: str) -> tuple:
    """The first page first, a folder's own page before the others in it."""
    *folders, last = name.split("/")
    return (bool(folders), folders, last not in _FOLDER_PAGES, last)


def public_packages() -> list:
    """Every public package with skills: name, version, one line, addresses.

    From the packages' metadata alone, so a page with the whole list is fast.
    """
    from .interface_catalog import distributions_with_skills

    rows = []
    for owner in sorted(filter(is_public_package, distributions_with_skills())):
        about = metadata.metadata(owner)
        rows.append(
            {
                "name": owner,
                "version": about["Version"],
                "summary": about.get("Summary") or "",
                "href": f"{ROOT}{quote(owner, safe='')}/",
                "text_url": f"{ROOT}{quote(owner, safe='')}/index.md",
            }
        )
    return rows


def package_skills(owner: str) -> list:
    """The skills of one package, each with its texts in reading order."""
    listing = installed_skill_guides(owner)
    if listing["state"] != "available":
        raise LookupError("The skills of this package cannot be read")
    skills: dict = {}
    for row in listing["entries"]:
        skills.setdefault(row["namespace"], []).append(row)
    return [_skill(owner, namespace, rows) for namespace, rows in skills.items()]


def _skill(owner: str, namespace: str, rows: list) -> dict:
    pages = [
        {
            "name": row["name"],
            "title": _title(row["name"]),
            "summary": row["summary"].replace("`", ""),
            "href": page_path(owner, namespace, row["name"]),
            "text_url": text_path(owner, namespace, row["name"]),
            "folder": dirname(row["name"]),
        }
        for row in sorted(rows, key=lambda row: _order(row["name"]))
    ]
    folders: dict = {}
    for page in pages:
        if page["name"] == FIRST:
            page["title"] = namespace
        folders.setdefault(page["folder"], []).append(page)
    root = skill_root(owner, namespace)
    return {
        "owner": owner,
        "namespace": namespace,
        "version": rows[0]["version"],
        "summary": next((p["summary"] for p in pages if p["name"] == FIRST), ""),
        "pages": pages,
        "folders": [
            {
                "path": path,
                "title": " / ".join(map(_title, path.split("/"))),
                "pages": found,
            }
            for path, found in folders.items()
        ],
        "text_url": f"{root}.md",
        "archive_url": f"{root}.zip",
    }


def find_skill(owner: str, namespace: str) -> dict:
    for skill in package_skills(owner):
        if skill["namespace"] == namespace:
            return skill
    raise LookupError("This package has no such skill")


# --------------------------------------------------------------------- text
_FRONT = re.compile(r"\A---\s*\n.*?\n---\s*(?:\n|\Z)", re.S)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_HREF = re.compile(r'(<a\b[^>]*?) href="([^"]*)"')


def page_html(skill: dict, text: dict):
    """One text as safe HTML. Its links to other texts of the skill open their pages."""
    from django.utils.safestring import mark_safe

    from apps.user_content import render_user_markdown

    body = _COMMENT.sub("", _FRONT.sub("", text["content"], count=1))
    html = render_user_markdown(
        body, ("fenced_code", "tables", "sane_lists", "toc"), raw_html=False
    )
    known = {page["name"]: page["href"] for page in skill["pages"]}
    here = dirname(text["name"])

    def link(found):
        head, address = found.groups()
        parts = urlsplit(address)
        if parts.scheme or parts.netloc or not parts.path or parts.path.startswith("/"):
            return found.group(0)
        target = normpath(join(here, unquote(parts.path)))
        name = target.removesuffix(".md")
        page = known.get(name) or known.get(f"{name}/{FIRST}")
        # A file that has no page here: its name stays, without a dead link.
        return f'{head} href="{page}"' if page else head

    return mark_safe(_HREF.sub(link, html))  # noqa: S308 -- sanitised above


def skill_text(skill: dict) -> str:
    """All texts of one skill in one, each under the name of its file."""
    parts = [
        f"# {skill['namespace']} ({skill['owner']} {skill['version']}): "
        f"all {len(skill['pages'])} pages\n"
    ]
    for page in skill["pages"]:
        text = read_installed_skill(skill["owner"], skill["namespace"], page["name"])
        parts.append(
            f"\n\n<!-- file: {page['name']}.md -->\n\n{text['content'].strip()}\n"
        )
    return "".join(parts)


def packages_text(base: str) -> str:
    """The list of all packages with skills, for a reader of plain text."""
    lines = [
        "# SciTeX skills",
        "",
        "> A skill is a set of short text pages that tell an AI agent how to use a package.",
        "",
        "Everything here can be read without an account. "
        f"Every page has a plain text address: put `.md` in place of the last slash. "
        f"All skills in one file: {base}{ROOT}all.zip",
        "",
    ]
    lines += [
        f"- [{row['name']}]({base}{row['text_url']}): {row['summary']}"
        for row in public_packages()
    ]
    return "\n".join(lines) + "\n"


def package_text(owner: str, base: str) -> str:
    """The list of the texts of one package."""
    lines = [f"# Skills of {owner}", ""]
    for skill in package_skills(owner):
        lines += [
            f"## {skill['namespace']}",
            "",
            *([skill["summary"], ""] if skill["summary"] else []),
            f"All pages in one text: {base}{skill['text_url']}",
            f"All files: {base}{skill['archive_url']}",
            "",
        ]
        lines += [
            f"- [{page['name']}]({base}{page['text_url']})"
            + (f": {page['summary']}" if page["summary"] else "")
            for page in skill["pages"]
        ]
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- downloads
_MAX_FILE = 2 * 1024 * 1024
#: The same files give the same bytes, whenever the archive is made.
_DATE = (2020, 1, 1, 0, 0, 0)


def skill_files(skill: dict) -> dict:
    """``{path in the skill: bytes}`` of everything the package ships for it."""
    owner, namespace = skill["owner"], skill["namespace"]
    files = {
        f"{page['name']}.md": read_installed_skill(owner, namespace, page["name"])[
            "content"
        ].encode()
        for page in skill["pages"]
    }
    marker = f"/_skills/{namespace}/"
    for shipped in metadata.distribution(owner).files or ():
        _, found, name = f"/{shipped.as_posix()}".partition(marker)
        parts = Path(name).parts
        # A text that is not listed is hidden, or not read; it is never added here.
        if not found or name.endswith(".md") or "__pycache__" in parts:
            continue
        if any(part.startswith(".") for part in parts):
            continue
        path = Path(shipped.locate())
        if (
            path.is_file()
            and not path.is_symlink()
            and path.stat().st_size <= _MAX_FILE
        ):
            body = path.read_bytes()
            if not is_hidden_file(namespace, name, body):
                files[name] = body
    return files


def _about(skills: list) -> bytes:
    lines = [
        "# Skills of SciTeX",
        "",
        "Each folder is one skill. Its first page is SKILL.md.",
        "Put the folders where your AI agent looks for skills, for example",
        "`~/.claude/skills/` for Claude Code.",
        "",
        "| Folder | Package | Version |",
        "|---|---|---|",
        *(f"| {s['namespace']} | {s['owner']} | {s['version']} |" for s in skills),
        "",
    ]
    return "\n".join(lines).encode()


def _archive(skills: list) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:

        def add(name, body):
            entry = zipfile.ZipInfo(name, _DATE)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            archive.writestr(entry, body)

        add("README.md", _about(skills))
        for skill in skills:
            for name, body in sorted(skill_files(skill).items()):
                add(f"{skill['namespace']}/{name}", body)
    return out.getvalue()


def skill_archive(skill: dict) -> bytes:
    return _keep(
        ("archive", skill["namespace"]), skill["owner"], lambda: _archive([skill])
    )


def all_skills_archive() -> bytes:
    """Every public skill in one file. The first time it takes some seconds."""

    def make():
        skills = []
        for row in public_packages():
            listing = installed_skill_guides(row["name"])
            if listing["state"] == "available" and listing["entries"]:
                skills += package_skills(row["name"])
        return _archive(skills)

    return _keep(("archive of all",), "scitex-dev", make)


# EOF
