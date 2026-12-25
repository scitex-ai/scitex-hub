"""The pane's material-grade check before an app operation runs.

An app operation (``app_operations``) that names a project file or folder in
its arguments may send that material to the AI serving the turn: as the
operation's result, or through the app's own pipeline. Before it runs, every
argument that names an existing path inside the selected project is checked
against the turn's clearance (``ActionContext.clearance``, the chosen
destination's own). A path graded higher
refuses the call: nothing runs, and the model and the user are told why.

The Hub's own operations (package ``hub``) are not checked: they return a
file's path and metadata, never its content. ``hub.files.get`` answers the pane
with a small file's text; ``file_contents`` checks its grade before that.

**The pane never lowers a grade.** A grade could otherwise be lowered first
and the material read after: by moving or deleting the grades file (or its
``.scitex`` folder), or by moving a material into a folder graded lower. So a
call that moves, copies or deletes the grades file or ``.scitex`` is
refused; one that writes the grades file is refused when the new rules would
lower any file's grade (raising them stays possible); the same holds for a
``source.json`` that records a grade; and so is a move or
copy that would put any material where its grade drops, and a
``hub.files.grade`` that would lower one
(:func:`regrade_refusal`, every package, ``hub`` included). The user still
changes grades in the file tree, over REST, or with ``scitex-hub``.

What it cannot see: an operation that reads materials it does not name (for
example "summarize every source"). The app checks those itself with
``project_app.services.grades.check`` before it sends them to an AI.
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterator

from django.utils import translation

from apps.infra.project_app.services import grades
from apps.infra.project_app.services.filesystem.permissions import (
    resolve_repository_path,
)

#: Longest argument text taken for a path (longer texts are prose, not paths).
_MAX_PATH = 1024


def named_texts(value) -> Iterator[str]:
    """Every text in an operation's arguments (inside lists and objects too)."""
    if isinstance(value, str):
        if 0 < len(value) <= _MAX_PATH:
            yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from named_texts(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from named_texts(item)


def project_folder(project) -> Path | None:
    """The project's directory on this host, if it has one."""
    from apps.infra.project_app.views.repository.api.git_utils import (
        get_project_path,
    )

    root = get_project_path(project) if project is not None else None
    return Path(root).resolve() if root and Path(root).is_dir() else None


def project_bases(project, root: Path) -> tuple[str, ...]:
    """The project's folder as a full path may name it: on this host, and as
    its owner's Workspace sees it (tools run there)."""
    from apps.workspace.console_app.services.workspace_owner import (
        container_project_dir,
    )

    inside = container_project_dir(project)
    # "/home/ann/proj/demo" is also "~/proj/demo" there.
    return str(root), inside, "~/" + "/".join(PurePosixPath(inside).parts[3:])


def named_target(root: Path, text: str, bases: tuple[str, ...] = ()) -> Path | None:
    """The file or folder of the project that *text* names, however it is written.

    A full path counts from any of *bases*, one that starts at ``/`` elsewhere
    from the project, and ``..`` is worked out. A pattern (``data/*.csv``)
    names the folder it searches. ``None``: it names nothing in the project.
    """
    path = posixpath.normpath(text.strip().removeprefix("file://").replace("\\", "/"))
    for base in bases:
        if path == base or path.startswith(base + "/"):
            path = path[len(base) :]
            break
    path = path.lstrip("/")
    target = resolve_repository_path(root, path)
    if target is not None and target.exists():
        return target
    parts = path.split("/")
    fixed = [i for i, part in enumerate(parts) if any(c in part for c in "*?[")]
    return resolve_repository_path(root, "/".join(parts[: fixed[0]])) if fixed else target


#: Packages whose operations never return a file's content.
CONTENT_FREE_PACKAGES = frozenset({"hub"})


def refusal(ctx, op, arguments: dict) -> grades.Refusal | None:
    """Why this call of *op* may not run for the turn's AI, or ``None`` when it may."""
    if getattr(op, "package", "") in CONTENT_FREE_PACKAGES:
        return None
    root = project_folder(ctx.project)
    if root is None:
        return None
    bases = project_bases(ctx.project, root)
    for text in named_texts(arguments):
        target = named_target(root, text, bases)
        if target is None or target == root or not target.exists():
            continue
        refused = grades.check(
            root, target.relative_to(root).as_posix(), ctx.clearance, ctx.destination
        )
        if refused is not None:
            return refused
    return None


#: Read-only verbs: they may name the grades file.
_READ_VERBS = frozenset({"list", "get", "search", "show", "read", "export"})
#: Most files a moved or copied folder is checked for (more: refused).
MAX_CHECKED_FILES = 10_000


@dataclass(frozen=True)
class Regrade:
    """Why a call would lower a material's grade."""

    path: str
    grade: str
    #: The grade it would have afterwards ("" = the grades file itself).
    new_grade: str = ""
    #: What would lower it: "move" (a move, copy or grades-file rewrite) or "grade";
    #: "unknown" when the places of the apps are not known, so nothing can be compared.
    kind: str = "move"

    def message(self, language: str | None = None) -> str:
        ja = (language or "").lower().startswith("ja")
        grade = grades.level_name(self.grade, language)
        new_grade = grades.level_name(self.new_grade, language)
        if self.kind == "unknown":
            return (
                "どの資料が機密かを今は確認できないため、AI はファイルを変更しません。"
                "数分後にもう一度お試しください。"
                if ja
                else "Which materials are confidential cannot be found out at the "
                "moment, so the AI changes no file. Try again in a few minutes."
            )
        if not self.new_grade:
            return (
                f"「{self.path}」は資料の等級を決めるファイルです。AI は変更できません。"
                "等級はご自身でファイル一覧かコマンドから変えてください。"
                if ja
                else f"'{self.path}' holds the materials' grades; the AI may not "
                "change it. Change grades yourself in the file tree or with "
                "scitex-hub."
            )
        if self.kind == "grade":
            return (
                f"「{self.path}」の等級を「{grade}」から「{new_grade}」に下げることは、"
                "AI にはできません。下げるならご自身でファイル一覧かコマンドから行ってください。"
                if ja
                else f"The AI may not lower '{self.path}' from {grade} to "
                f"{new_grade}. Lower it yourself in the file tree or with "
                "scitex-hub if you mean to."
            )
        return (
            f"「{self.path}」（等級「{grade}」）をそこへ置くと等級が「{new_grade}」"
            "に下がるため、AI はこの移動・複製をしません。必要ならご自身で行ってください。"
            if ja
            else f"Putting '{self.path}' (graded {grade}) there would lower it "
            f"to {new_grade}, so the AI does not move or copy it. Do it "
            "yourself if you mean to."
        )


def _verb(op) -> str:
    return getattr(op, "verb", "") or ""


def _named_paths(root: Path, bases, arguments: dict) -> list[str]:
    """Project-relative paths the call names (the v1 ``file_id`` writes ``/`` as ``~``)."""
    texts = list(named_texts(arguments))
    file_id = arguments.get("file_id")
    if isinstance(file_id, str):
        texts.append(file_id.replace("~", "/"))
    named = []
    for text in texts:
        target = named_target(root, text, bases)
        if target is not None and target != root:
            named.append(target.relative_to(root).as_posix())
    return named


def touches_grades_file(relative: str) -> bool:
    """Whether *relative* is the grades file or a folder that holds it."""
    grades_file = PurePosixPath(grades.GRADES_FILE)
    path = PurePosixPath(relative)
    return path == grades_file or path in grades_file.parents


def _lowered(root: Path, source: str, destination: str) -> Regrade | None:
    """The first material under *source* whose grade drops at *destination*."""
    origin = root / source
    if origin.is_dir():
        files = [p for p in origin.rglob("*") if p.is_file()]
        if len(files) > MAX_CHECKED_FILES:
            return Regrade(source, grades.grade_of(root, source, folder=True), "?")
        pairs = [
            (p.relative_to(root).as_posix(), f"{destination}/{p.relative_to(origin).as_posix()}")
            for p in files
        ]
    else:
        pairs = [(source, destination)]
    # The records a folder holds move with it; those above it do not.
    arrives = grades.recorded_above(root, str(PurePosixPath(destination).parent))
    for old, new in pairs:
        before = grades.strictest(
            grades.grade_of(root, old),
            grades.recorded_above(root, str(PurePosixPath(old).parent)),
        )
        after = grades.strictest(
            grades.grade_of(root, new), arrives, _moves_along(root, source, old)
        )
        if grades.rank(after) < grades.rank(before):
            return Regrade(old, before, after)
    return None


def _moves_along(root: Path, source: str, relative: str) -> str | None:
    """The strictest grade recorded for *relative* inside the moved *source*."""
    found = None
    for folder in PurePosixPath(relative).parents:
        if not folder.is_relative_to(source):
            break
        found = grades.strictest(
            found, grades.grade_in_record(root / folder / grades.SOURCE_RECORD)
        )
    return found


def _record_lowers(root: Path, op, relative: str, content) -> bool:
    """Whether the call takes a recorded grade away, or writes a lower one."""
    if PurePosixPath(relative).name != grades.SOURCE_RECORD:
        return False
    before = grades.grade_in_record(root / relative)
    if before is None:
        return False
    if _verb(op) not in ("create", "update") or not isinstance(content, str):
        return True
    after = grades.stated_grade(content)
    return after is None or grades.rank(after) < grades.rank(before)


def _project_files(root: Path) -> list[str] | None:
    """Every file of the project but Git's (``None``: more than can be checked)."""
    files = []
    for path in root.rglob("*"):
        if ".git" in path.relative_to(root).parts or not path.is_file():
            continue
        files.append(path.relative_to(root).as_posix())
        if len(files) > MAX_CHECKED_FILES:
            return None
    return files


def _rewrite_lowers(root: Path, content) -> Regrade | None:
    """The first file whose grade the grades file's new *content* would lower."""
    if not isinstance(content, str):
        return Regrade(grades.GRADES_FILE, "")
    try:
        new_rules = grades.parse(content)
    except grades.GradesFileError:
        new_rules = None  # an invalid file fails closed: nothing is lowered
    return _first_lowered(root, grades.rules_of(root), new_rules)


def _first_lowered(root: Path, old_rules, new_rules, under: str = "") -> Regrade | None:
    """The first file (inside *under*) graded lower by *new_rules* than by *old_rules*."""
    files = _project_files(root)
    if files is None:
        return Regrade(grades.GRADES_FILE, "")
    for relative in files:
        if under and relative != under and not relative.startswith(under + "/"):
            continue
        before = grades.grade_under(old_rules, relative)
        after = grades.grade_under(new_rules, relative)
        if grades.rank(after) < grades.rank(before):
            return Regrade(relative, before, after)
    return None


def _regrade_lowers(root: Path, arguments: dict) -> Regrade | None:
    """``hub.files.grade``: the first file the new grade would lower."""
    file_id, grade = arguments.get("file_id"), arguments.get("grade")
    if not isinstance(file_id, str) or grade not in grades.ids():
        return None  # the operation itself refuses it
    target = resolve_repository_path(root, file_id.replace("~", "/"))
    if target is None or target == root or not target.exists():
        return None
    relative = target.relative_to(root).as_posix()
    old_rules = grades.rules_of(root)
    new_rules = grades.with_rule(old_rules, relative, grade, folder=target.is_dir())
    lowered = _first_lowered(root, old_rules, new_rules, under=relative)
    if lowered is None or not lowered.new_grade:
        return lowered
    return Regrade(lowered.path, lowered.grade, lowered.new_grade, kind="grade")


def regrade_refusal(ctx, op, arguments: dict) -> Regrade | None:
    """Why this call would lower a material's grade, or ``None`` when it would not."""
    root = project_folder(ctx.project)
    if root is None or _verb(op) in _READ_VERBS:
        return None
    if not grades.places_known():
        return Regrade(grades.GRADES_FILE, "", kind="unknown")
    if _verb(op) == "grade" and getattr(op, "package", "") == "hub":
        lowered = _regrade_lowers(root, arguments)
        if lowered is not None:
            return lowered
    bases = project_bases(ctx.project, root)
    for relative in _named_paths(root, bases, arguments):
        if _record_lowers(root, op, relative, arguments.get("content")):
            return Regrade(relative, "")
        if not touches_grades_file(relative):
            continue
        if relative == grades.GRADES_FILE and _verb(op) in ("create", "update"):
            lowered = _rewrite_lowers(root, arguments.get("content"))
            if lowered is not None:
                return lowered
            continue
        return Regrade(relative, "")
    to_path = arguments.get("to_path")
    file_id = arguments.get("file_id")
    if _verb(op) in ("move", "copy") and isinstance(to_path, str) and isinstance(file_id, str):
        source = resolve_repository_path(root, file_id.replace("~", "/"))
        target = resolve_repository_path(root, to_path)
        if source is not None and target is not None and source.exists():
            return _lowered(
                root, source.relative_to(root).as_posix(), target.relative_to(root).as_posix()
            )
    return None


def refused_result(refused) -> dict:
    """The operation's answer when a grade check refuses it."""
    result = {
        "ok": False,
        "status": 403,
        "error": refused.message(translation.get_language()),
        "grade": refused.grade,
    }
    if isinstance(refused, grades.Refusal):
        result["clearance"] = refused.clearance
    return result
