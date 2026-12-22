"""Grades of a project's materials: which AI may receive a file's content.

Operator, 2026-12-21: grade the source materials, and let the grade decide
whether a material may go to an AI outside the deployment or must stay
inside. Generic for every app, not SERI's own.

* **Grades**, lowest to highest: ``public`` < ``internal`` < ``confidential``.
* **Where.** A project grades its files in ``.scitex/grades.yaml``, a project
  file like any other (versioned; editable in the file tree, over
  ``hub.files.*`` and with ``scitex-hub project files``)::

      grades:
        - path: sources/interviews/     # a folder: everything inside it
          grade: confidential
        - path: "*.pdf"
          grade: internal
        - path: sources/press-release.pdf
          grade: public

  The **last** rule that matches a path decides (as in ``.gitignore``), so
  list broad rules first and exceptions after. ``*`` and ``?`` are shell
  wildcards and ``*`` crosses folders. A path no rule matches is
  :data:`DEFAULT_GRADE`.
* **Fails closed.** A grades file that cannot be read or does not validate
  makes every file of the project ``confidential`` until it is fixed, so a
  typo never lets a material out.
* **A source's own record.** An app may record a grade beside a material, as
  ``confidentiality`` in the ``source.json`` of its folder. :func:`check`
  takes the stricter of that and the grades file, so a record never lets a
  material out that the grades file keeps in, nor the other way round.
* **Who may receive what.** An AI destination has a *clearance*, the highest
  grade it may receive (``assistant.destinations``, ``clearance``).
  :func:`check` answers whether one file may go to one destination, and why
  not; a folder carries the highest grade of anything graded inside it.

Apps that send a project file to an AI themselves call :func:`check` first;
the assistant pane checks for them (``assistant.app_operations``).
"""

from __future__ import annotations

import fnmatch
import json
import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath

logger = logging.getLogger(__name__)

#: Lowest to highest.
GRADES = ("public", "internal", "confidential")
DEFAULT_GRADE = "internal"
#: What every file is when the grades file is unreadable or invalid.
FAIL_CLOSED_GRADE = "confidential"
GRADES_FILE = ".scitex/grades.yaml"
#: The record an app keeps beside a material, and its field for the grade.
SOURCE_RECORD = "source.json"
RECORD_FIELD = "confidentiality"
#: Most entries looked at for the records inside a folder (more: closed).
MAX_RECORD_ENTRIES = 20_000


def rank(grade: str) -> int:
    """The grade's position (``public`` = 0); ValueError for an unknown one."""
    try:
        return GRADES.index(grade)
    except ValueError:
        raise ValueError(f"unknown grade {grade!r}; one of {', '.join(GRADES)}")


def may_receive(clearance: str, grade: str) -> bool:
    """True when a destination cleared for *clearance* may receive *grade*."""
    return rank(grade) <= rank(clearance)


class GradesFileError(ValueError):
    """The project's grades file does not validate."""


@dataclass(frozen=True)
class Rule:
    path: str
    grade: str

    def matches(self, relative: str) -> bool:
        pattern = self.path.strip("/")
        if fnmatch.fnmatchcase(relative, pattern):
            return True
        return relative.startswith(pattern + "/")

    def lies_inside(self, folder: str) -> bool:
        """True when the rule names something inside *folder*."""
        return folder == "" or self.path.strip("/").startswith(folder + "/")


def parse(text: str) -> tuple[Rule, ...]:
    """The rules of a grades file's text; :class:`GradesFileError` if invalid."""
    import yaml

    try:
        data = yaml.safe_load(text) if text.strip() else {}
    except yaml.YAMLError as exc:
        raise GradesFileError(f"not YAML: {exc}") from exc
    data = data or {}
    if not isinstance(data, dict) or not isinstance(data.get("grades", []), list):
        raise GradesFileError("expected 'grades:' with a list of {path, grade}")
    rules = []
    for number, raw in enumerate(data.get("grades") or [], start=1):
        if not isinstance(raw, dict) or not isinstance(raw.get("path"), str):
            raise GradesFileError(f"rule {number}: needs a 'path' text")
        path = raw["path"].strip()
        if not path.strip("/") or ".." in PurePosixPath(path).parts:
            raise GradesFileError(
                f"rule {number}: path {path!r} is not inside the project"
            )
        grade = raw.get("grade")
        if grade not in GRADES:
            raise GradesFileError(
                f"rule {number}: grade {grade!r} is not one of {', '.join(GRADES)}"
            )
        rules.append(Rule(path, grade))
    return tuple(rules)


#: Most files looked at for :func:`all_public`; a larger project counts as not.
MAX_PUBLIC_FILES = 5_000


def all_public(root: Path | None) -> bool:
    """Whether every file of the project at *root* is graded ``public``."""
    rules = rules_of(root) if root is not None else None
    if not rules:
        return False
    seen = 0
    for path in Path(root).rglob("*"):
        relative = path.relative_to(root)
        if ".git" in relative.parts or not path.is_file():
            continue
        seen += 1
        if seen > MAX_PUBLIC_FILES:
            return False
        if grade_under(rules, relative.as_posix()) != "public":
            return False
    return True


def rules_of(root: Path) -> tuple[Rule, ...] | None:
    """The project's rules; ``None`` when its grades file is unreadable or invalid.

    Parsed once per version of the file (its path, mtime and size), so a
    listing of many files reads it once.
    """
    target = Path(root) / GRADES_FILE
    try:
        stat = target.stat()
    except FileNotFoundError:
        return ()
    except OSError as exc:
        logger.warning("grades file %s unreadable, failing closed: %s", target, exc)
        return None
    if not target.is_file():
        return None
    return _rules_of_version(str(target), stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=256)
def _rules_of_version(target: str, _mtime_ns: int, _size: int):
    try:
        return parse(Path(target).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, GradesFileError) as exc:
        logger.warning("grades file %s refused, failing closed: %s", target, exc)
        return None


def _normal(relative: str) -> str:
    """``a/b`` for ``/a/b/``, ``./a/b`` or ``a//b``; ``""`` for the project root."""
    text = str(PurePosixPath(relative.strip().strip("/") or "."))
    return "" if text == "." else text


def grade_of(root: Path, relative: str, *, folder: bool = False) -> str:
    """The grade of one project-relative path (a folder: its highest inside)."""
    return grade_under(rules_of(root), relative, folder=folder)


def grade_under(rules, relative: str, *, folder: bool = False) -> str:
    """The grade *rules* give a path (``None`` rules: the file failed, so closed)."""
    if rules is None:
        return FAIL_CLOSED_GRADE
    relative = _normal(relative)
    grade = DEFAULT_GRADE
    for rule in rules:
        if relative and rule.matches(relative):
            grade = rule.grade
    if folder:
        inside = [rule.grade for rule in rules if rule.lies_inside(relative)]
        grade = max([grade, *inside], key=rank)
    return grade


def stated_grade(text: str) -> str | None:
    """The grade a ``source.json``'s text states; ``None`` when it states none.

    Text that cannot be read, or states something that is not a grade, is
    :data:`FAIL_CLOSED_GRADE`.
    """
    try:
        record = json.loads(text)
    except ValueError:
        return FAIL_CLOSED_GRADE
    if not isinstance(record, dict):
        return FAIL_CLOSED_GRADE
    stated = record.get(RECORD_FIELD)
    if stated in (None, ""):
        return None
    return stated if stated in GRADES else FAIL_CLOSED_GRADE


def grade_in_record(path: Path) -> str | None:
    """The grade the record at *path* states; ``None`` without one."""
    try:
        text = path.read_text(encoding="utf-8")
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, ValueError) as exc:
        logger.warning("source record %s unreadable, failing closed: %s", path, exc)
        return FAIL_CLOSED_GRADE
    return stated_grade(text)


def strictest(*grades: str | None) -> str | None:
    """The highest of *grades*, ``None`` left out."""
    return max((grade for grade in grades if grade), key=rank, default=None)


def recorded_above(root: Path, folder: str) -> str | None:
    """The strictest grade recorded in *folder* or a folder it lies in.

    *folder* is project-relative and need not exist.
    """
    parts = PurePosixPath(_normal(folder)).parts
    return strictest(
        *(
            grade_in_record(Path(root).joinpath(*parts[:depth]) / SOURCE_RECORD)
            for depth in range(len(parts) + 1)
        )
    )


def recorded_grade(root: Path, relative: str) -> str | None:
    """The strictest grade recorded for a path in ``source.json`` files.

    Those of the folders it lies in count, up to the project's root, and for
    a folder also those inside it. ``None``: nothing is recorded.
    """
    relative = _normal(relative)
    target = Path(root) / relative
    if not target.is_dir():
        return recorded_above(root, str(PurePosixPath(relative).parent))
    found = [recorded_above(root, relative)]
    for number, path in enumerate(target.rglob("*")):
        if number >= MAX_RECORD_ENTRIES:
            return FAIL_CLOSED_GRADE
        if path.name == SOURCE_RECORD:
            found.append(grade_in_record(path))
    return strictest(*found)


@dataclass(frozen=True)
class Refusal:
    """Why a material may not go to a destination."""

    path: str
    grade: str
    clearance: str
    destination: str

    def message(self, language: str | None = None) -> str:
        if (language or "").lower().startswith("ja"):
            return (
                f"「{self.path}」の等級は {self.grade} です。選ばれた AI"
                f"（{self.destination}）が受け取れるのは {self.clearance} までなので、"
                "この資料は送っていません。"
            )
        return (
            f"'{self.path}' is graded {self.grade}; the chosen AI "
            f"({self.destination}) may receive up to {self.clearance}, so this "
            "material was not sent."
        )


def check(
    root: Path, relative: str, clearance: str, destination: str = ""
) -> Refusal | None:
    """``None`` when an AI cleared for *clearance* may receive the path, else why not.

    *relative* is a project-relative file or folder; *destination* names the
    AI in the refusal (an ``AssistantDestination``'s ``label``). Apps call
    this before they send a project file to an AI themselves.
    """
    target = Path(root) / _normal(relative)
    grade = grade_of(root, relative, folder=target.is_dir())
    grade = strictest(grade, recorded_grade(root, relative))
    if may_receive(clearance, grade):
        return None
    return Refusal(_normal(relative), grade, clearance, destination)


def with_rule(rules, relative: str, grade: str, *, folder: bool = False):
    """*rules* with one for exactly *relative* last (any earlier one for it dropped).

    The last matching rule decides, so the new rule grades the path, and for
    a folder everything inside it. ``None`` *rules* (a broken file) stay
    ``None``: a broken file is fixed by hand, never overwritten.
    """
    if rules is None:
        return None
    rank(grade)
    path = _normal(relative) + ("/" if folder else "")
    kept = [rule for rule in rules if rule.path.strip("/") != path.strip("/")]
    return (*kept, Rule(path, grade))


def render(rules) -> str:
    """The text of a grades file holding *rules* (comments are not kept)."""
    import yaml

    body = yaml.safe_dump(
        {"grades": [{"path": rule.path, "grade": rule.grade} for rule in rules]},
        sort_keys=False,
        allow_unicode=True,
    )
    return (
        "# Material grades: public < internal < confidential. The last matching\n"
        "# rule decides; a path no rule matches is internal.\n" + body
    )


def set_grade(root: Path, relative: str, grade: str) -> str:
    """Grade one file or folder in the project's grades file; its grade afterwards.

    Raises:
        GradesFileError: the grades file does not validate (fix it first).
        ValueError: *grade* is not a grade.
    """
    rank(grade)
    target = Path(root) / GRADES_FILE
    rules = with_rule(
        rules_of(root), relative, grade, folder=(Path(root) / _normal(relative)).is_dir()
    )
    if rules is None:
        raise GradesFileError(f"{GRADES_FILE} does not validate; fix it first")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.write")
    temp.write_text(render(rules), encoding="utf-8")
    temp.replace(target)
    return grade_of(root, relative, folder=(Path(root) / _normal(relative)).is_dir())

