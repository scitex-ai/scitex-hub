"""A change that brings a key into a project: stopped, or told to its owner.

* Public project: the change is stopped, with the file, the line, the kind of
  key and what to do. Its owner can say that the text is not a real key
  (``key_findings``).
* Private project: the change is saved, and the owner gets one mail per place
  (``key_mail``).

Every way into a project ends at one of these:

* :func:`check_save` before a file is written. Whoever writes a project file
  calls it with the path and the content; it finds the project itself.
* :func:`check_commit` before the Hub commits what is staged.
* :func:`check_push` for the text of new commits, sent by the hook on the Git
  server (``gitea_app.views.push_check``).
* :func:`look_at` for files that are written already: what the AI's programs
  leave behind. Nothing can be stopped there, so the owner is told.

Only what is new counts: a key that already stood at that place does not stop
an edit elsewhere in the file. Links are followed as the writers follow them.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Iterable, Iterator
from pathlib import Path

from django.conf import settings
from django.http import JsonResponse
from django.utils import translation
from django.utils.translation import gettext as _
from scitex_security.secrets_in_text import MAX_FILE_BYTES

from apps.infra.gitea_app.webhook_auth import (
    gitea_webhook_secret,
    sign_gitea_body,
)
from apps.infra.project_app.services import project_git
from config.data_roots import orgs_data_root, users_data_root

from . import key_mail
from .key_findings import (
    NAMED,
    Found,
    KeysFound,
    answer_hint,
    find_in_bytes,
    find_in_text,
    page_url,
    places,
    remember,
    without_answered,
)

logger = logging.getLogger(__name__)

_GIT_SECONDS = 60

#: What git is told, here and in the hook on the Git server: no external
#: programs, and files above the finder's limit count as data.
#: ``deployment/docker/common/gitea/hooks/pre-receive`` repeats these words.
_GIT_PLAIN = (
    "-c",
    "core.attributesFile=/dev/null",
    "-c",
    f"core.bigFileThreshold={MAX_FILE_BYTES + 1}",
)
_DIFF_PLAIN = ("-U0", "-M", "--no-ext-diff", "--no-textconv", "--no-color",
    "--src-prefix=a/", "--dst-prefix=b/")  # fmt: skip


class KeysInChange(KeysFound):
    """The change would bring keys into a public project, so it was not made."""

    def __init__(self, project, found: list[Found], *, committing: bool = False):
        words = {"places": places(found)}
        if committing:
            message = (
                _(
                    "Not committed: the change brings a key into a public project, "
                    "where everyone could read it: %(places)s. Make a new key at the "
                    "service, take this one out of the file, and commit again."
                )
                % words
            )
        else:
            message = (
                _(
                    "Not saved: the change brings a key into a public project, "
                    "where everyone could read it: %(places)s. Make a new key at the "
                    "service, take this one out, and save again."
                )
                % words
            )
        super().__init__(
            f"{message} {answer_hint(project)}", found, code="keys_in_change"
        )

    def words(self) -> str:
        """The message, written for the user."""
        return str(self)

    def as_json(self) -> JsonResponse:
        """The answer of a JSON view."""
        return JsonResponse(
            {"success": False, "error": str(self), "code": "keys_in_change"},
            status=422,
        )


# --------------------------------------------------------------------------
# which project a path belongs to
# --------------------------------------------------------------------------


def project_at(target) -> tuple[object, str] | None:
    """``(project, path inside it)`` of a file on this host, or ``None``."""
    from ..models import Project

    real = Path(os.path.realpath(target))
    for root, owner in (
        (users_data_root(), "owner__username"),
        (orgs_data_root(), "org_owner__slug"),
    ):
        try:
            parts = real.relative_to(os.path.realpath(root)).parts
        except ValueError:
            continue
        # <owner>/proj/<slug>/<the file>
        if len(parts) < 4 or parts[1] != "proj":
            continue
        rows = Project.objects.filter(**{owner: parts[0], "slug": parts[2]})
        if owner == "owner__username":
            rows = rows.filter(org_owner__isnull=True)
        project = rows.select_related("owner").first()
        if project is not None:
            return project, "/".join(parts[3:])
    return None


# --------------------------------------------------------------------------
# one file, before it is written
# --------------------------------------------------------------------------


def _on_disk(path: Path) -> bytes:
    """The bytes of a project file; none for one that lies anywhere else."""
    real = os.path.realpath(path)
    for root in (users_data_root(), orgs_data_root()):
        if real.startswith(os.path.realpath(root) + os.sep):
            try:
                if os.path.getsize(real) > MAX_FILE_BYTES:
                    return b""
                with open(real, "rb") as file:
                    return file.read()
            except OSError:
                return b""
    return b""


def _content(data) -> bytes:
    """The bytes of a text, bytes, a file on disk or an uploaded file."""
    if isinstance(data, str):
        return data.encode("utf-8", "surrogatepass")
    if isinstance(data, (bytes, bytearray)):
        return bytes(data)
    if isinstance(data, Path):
        return _on_disk(data)
    # an uploaded file: read, and put back to its start for the writer
    if data.size > MAX_FILE_BYTES:
        return b""
    data.seek(0)
    content = data.read()
    data.seek(0)
    return content


def check_save(target, data, *, follow_link: bool = True) -> None:
    """Before *data* is written to the file *target*. Raises :class:`KeysInChange`.

    Cheap for almost every file: the project is looked up only when the
    content holds a key. ``follow_link=False``: the writer replaces a link at
    *target* instead of writing to the file it points at.
    """
    content = _content(data)
    if not find_in_bytes(content, ""):
        return
    target = Path(target)
    replaces_link = not follow_link and target.is_symlink()
    at = project_at(target.parent / "file" if replaces_link else target)
    if at is None:
        return
    project, path = at
    if replaces_link:
        path = path.removesuffix("file") + target.name
    found = find_in_bytes(content, path)
    before = b"" if replaces_link else _content(target)
    there = {f.place for f in find_in_bytes(before, path)}
    _judge(project, [f for f in found if f.place not in there])


def check_move(source, target) -> None:
    """Before the file or folder *source* becomes *target* (another project's)."""
    source, target = Path(source), Path(target)
    if not source.is_dir():
        check_save(target, source)
        return
    for folder, _names, files in os.walk(source):
        for name in files:
            file = Path(folder, name)
            check_save(target / file.relative_to(source), file)


def _judge(project, found: list[Found], *, committing: bool = False) -> None:
    """Stop it (public), or remember it and tell the owner afterwards."""
    found = without_answered(project, found)
    if not found:
        return
    public = project.visibility == "public"
    remember(project, found, saved=not public)
    logger.warning(
        "project %s: a change with keys was %s: %s",
        project.pk,
        "stopped" if public else "saved",
        sorted({f.kind for f in found}),
    )
    if public:
        raise KeysInChange(project, found, committing=committing)
    key_mail.tell_owner_later(project)


def look_at(project, root, paths: Iterable[str]) -> None:
    """Files of *project* that a program has written already: tell the owner."""
    root = Path(os.path.realpath(root))
    found = []
    for path in paths:
        file = root / path
        # A link, also of a folder above the file, may lead into another project.
        if file.is_file() and Path(os.path.realpath(file)) == file:
            found += find_in_bytes(_content(file), path)
    found = without_answered(project, found)
    if found:
        remember(project, found, saved=True)
        key_mail.tell_owner_later(project)


# --------------------------------------------------------------------------
# what commits bring in
# --------------------------------------------------------------------------

_HUNK = re.compile(rb"^(@@+) ((?:-\d+(?:,\d+)? )+)\+(\d+)(?:,(\d+))? @@+")
_ESCAPE = re.compile(rb"\\([0-7]{3}|.)")
_ESCAPED = {b"n": b"\n", b"t": b"\t", b"r": b"\r"}


def _name(line: bytes) -> str:
    """The file a ``+++ b/...`` line names."""
    # git ends a name that holds a space with a tab
    name = line[4:].rstrip(b"\r\n").removesuffix(b"\t")
    if name.startswith(b'"') and name.endswith(b'"'):
        name = _ESCAPE.sub(
            lambda m: (
                bytes([int(m[1], 8)]) if len(m[1]) == 3 else _ESCAPED.get(m[1], m[1])
            ),
            name[1:-1],
        )
    return name.removeprefix(b"b/").decode("utf-8", "replace")


def _count(sizes: bytes) -> list[int]:
    """The old sizes in ``-1,2 -3 ``."""
    return [int(s.partition(b",")[2] or 1) for s in sizes.split()]


def found_in_diff(
    lines: Iterable[bytes], folder: str = ""
) -> Iterator[tuple[Found, str]]:
    """The keys in the lines that a ``git log -p -c`` or ``git diff`` adds.

    Yields each with the commit's hash ("" for a plain diff). In a merge only
    what no parent has counts. *folder* is the repository's place in the
    project (``writer/``). The sizes in each hunk's head say how far it
    goes, so a line of a file that looks like a head is read as text.
    """
    commit, path = "", ""
    added: list[bytes] = []
    numbers: list[int] = []

    def of_this_file():
        if added:
            text = b"\n".join(added).decode("utf-8", "replace")
            for f in find_in_text(text, path):
                yield Found(f.kind, f.path, numbers[f.line - 1], f.place), commit
        added.clear()
        numbers.clear()

    olds: list[int] = []
    new = 0
    at = 0
    for line in lines:
        if new or any(olds):
            if line.startswith(b"\\"):  # "\ No newline at end of file"
                continue
            marks = line[: len(olds)]
            gone = b"-" in marks
            for i in range(len(olds)):
                if marks[i : i + 1] == (b"-" if gone else b" "):
                    olds[i] -= 1
            if not gone:
                new -= 1
                if marks == b"+" * len(olds):
                    if numbers and numbers[-1] != at - 1:
                        # not neighbours in the file: nothing spans the gap
                        added.append(b"\x01")
                        numbers.append(at)
                    added.append(line[len(olds) :].rstrip(b"\r\n"))
                    numbers.append(at)
                at += 1
            continue
        if head := _HUNK.match(line):
            olds = _count(head[2])
            at = int(head[3])
            new = int(head[4] or 1)
        elif line.startswith(b"commit "):
            yield from of_this_file()
            commit = line[7:].strip().decode("ascii", "replace")
        elif line.startswith(b"diff "):
            yield from of_this_file()
        elif line.startswith(b"+++ "):
            path = folder + _name(line)
    yield from of_this_file()


def _git_words(directory, *args) -> list[str]:
    """What a git command answers, in words; none when it fails."""
    done = project_git.run(
        ["git", *args], cwd=directory, capture_output=True, timeout=_GIT_SECONDS
    )
    return [] if done.returncode else done.stdout.decode("utf-8", "replace").split()


def check_commit(directory) -> str:
    """Before the Hub commits what is staged in *directory*.

    Raises :class:`KeysInChange` for a public project. A directory that is no
    project's (and a project without a repository) is not looked at.

    Returns what was checked (Git's name for the staged tree), for
    :func:`checked_options`; "" when that is not wanted or not known.
    """
    at = project_at(Path(directory) / "file")
    if at is None:
        return ""
    # Before the diff: what is staged meanwhile then has another name.
    tree = _git_words(directory, "write-tree") if _pushes_are_checked() else []
    folder = at[1].removesuffix("file")
    done = project_git.run(
        ["git", *_GIT_PLAIN, "diff", "--cached", "-p", *_DIFF_PLAIN],
        cwd=directory,
        capture_output=True,
        timeout=_GIT_SECONDS,
    )
    if done.returncode:
        # The commit that follows fails on the same repository, and says why.
        logger.warning("project %s: staged changes not readable", at[0].pk)
        return ""
    found = [f for f, _commit in found_in_diff(done.stdout.split(b"\n"), folder)]
    _judge(at[0], found, committing=True)
    return "".join(tree)


def _pushes_are_checked() -> bool:
    return settings.SCITEX_HUB_PUSH_CHECK_ENABLED


def checked_options(directory, tree: str, remote: str = "origin") -> list[str]:
    """Options for the ``git push`` that follows :func:`check_commit` and a commit.

    They name the commit the Hub has just checked, signed, so that the hook on
    the Git server does not check it again. Only when the commit holds exactly
    *tree* (a hook of the repository may have changed it), and only for our own
    Git server: others may refuse a push with options.
    """
    if not tree:
        return []
    head = _git_words(directory, "rev-parse", "HEAD", "HEAD^{tree}")
    url = "".join(_git_words(directory, "remote", "get-url", "--push", remote))
    if head[1:] != [tree] or not url.startswith(settings.GITEA_URL.rstrip("/") + "/"):
        return []
    signature = sign_gitea_body(
        f"scitex-checked {head[0]}".encode(), gitea_webhook_secret()
    )
    return ["-o", f"scitex-checked={head[0]}:{signature}"]


def pushed_project(owner: str, repository: str):
    """The project behind a repository on the Git server, or ``None``."""
    from django.db.models import Q

    from ..models import Project

    rows = Project.objects.select_related("owner").filter(
        Q(owner__username__iexact=owner) | Q(org_owner__slug__iexact=owner)
    )
    return (
        rows.filter(gitea_repo_name__iexact=repository).first()
        or rows.filter(slug__iexact=repository).first()
    )


def check_push(owner: str, repository: str, lines, *, public: bool) -> str:
    """What to say to a push whose new commits are *lines*; "" lets it in.

    ``public``: whether the Git server shows the repository to everyone. The
    push is stopped when either side calls it public. A repository that is no
    project (an organisation's own) has no owner to tell and no page to
    answer on.
    """
    found: dict[str, tuple[Found, str]] = {}
    for f, commit in found_in_diff(lines):
        found.setdefault(f.place, (f, commit))
    if not found:
        return ""
    project = pushed_project(owner, repository.removesuffix(".wiki"))
    public = public or (project is not None and project.visibility == "public")
    keep = [f for f, _commit in found.values()]
    if project is not None:
        keep = without_answered(project, keep)
        remember(project, keep, saved=not public)
    if not keep:
        return ""
    logger.warning(
        "push to %s with keys was %s: %s",
        f"project {project.pk}" if project is not None else "a repository",
        "stopped" if public else "let in",
        sorted({f.kind for f in keep}),
    )
    if not public:
        if project is not None:
            key_mail.tell_owner_later(project)
        return ""
    commits = {f.place: commit for f, commit in found.values()}
    parts = []
    # The Hub stores no language for an account, and git shows plain text.
    for language in ("en", "ja"):
        with translation.override(language):
            parts.append(_push_message(project, keep, commits))
    return "\n\n".join(parts) + "\n"


def _push_message(project, found: list[Found], commits: dict[str, str]) -> str:
    lines = [_("This push was stopped: it brings a key into a public project."), ""]
    for f in found[: 2 * NAMED]:
        lines.append(
            "  - "
            + _("%(kind)s in %(path)s, line %(line)s (commit %(commit)s)")
            % {
                "kind": f.kind,
                "path": f.path,
                "line": f.line,
                "commit": commits[f.place][:10],
            }
        )
    if len(found) > 2 * NAMED:
        lines.append("  - " + _("and %(n)s more") % {"n": len(found) - 2 * NAMED})
    lines += [
        "",
        _("What to do:"),
        "  1. " + _("Make a new key at the service, and stop using this one."),
        "  2. "
        + _(
            "Take the key out of these commits (git commit --amend, or git rebase -i)."
        ),
        "  3. " + _("Push again."),
    ]
    if project is not None:
        lines += [
            "",
            _(
                "Not a real key? Who manages the project can say so here, then push again:"
            ),
            "  " + page_url(project),
        ]
    return "\n".join(lines)


__all__ = [
    "KeysInChange",
    "check_commit",
    "check_move",
    "check_push",
    "check_save",
    "checked_options",
    "found_in_diff",
    "look_at",
    "project_at",
]


# EOF
