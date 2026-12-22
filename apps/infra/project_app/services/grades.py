"""Grades of a project's materials: which AI may receive a file's content.

Operator, 2026-12-21: grade the source materials, and let the grade decide
whether a material may go to an AI outside the deployment or must stay
inside. The rules themselves are ``scitex_sdk.grades``, one module for the
Hub and every app (grades, ``.scitex/grades.yaml``, a source's own record,
places, links; read its docstring). This module is the Hub's side of it:

* **The places of every app.** An app declares beside its operations where it
  keeps what people told it (``build_plugin(..., places=[...])``).
  :func:`app_places` collects them from every app this Hub admits, and the
  functions here that answer "which grade?" always pass them on: another
  package's operation may name the same file, and no caller can forget them.
  So import from HERE in the Hub, never from ``scitex_sdk.grades``.
* **Who may receive what.** An AI destination has a *clearance*
  (``assistant.destinations``). Apps that send a project file to an AI
  themselves call :func:`check` first; the assistant pane checks for them
  (``assistant.grade_gate``), which also keeps an AI from lowering a grade.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from scitex_sdk import grades as shared
from scitex_sdk.grades import (
    DEFAULT_GRADE,
    FAIL_CLOSED_GRADE,
    GRADES,
    GRADES_FILE,
    RECORD_FIELD,
    SOURCE_RECORD,
    GradesFileError,
    Place,
    Refusal,
    Rule,
    grade_in_record,
    may_receive,
    parse,
    rank,
    recorded_above,
    recorded_grade,
    render,
    rules_of,
    stated_grade,
    strictest,
    with_rule,
)

__all__ = [
    "DEFAULT_GRADE",
    "FAIL_CLOSED_GRADE",
    "GRADES",
    "GRADES_FILE",
    "GradesFileError",
    "Place",
    "RECORD_FIELD",
    "Refusal",
    "Rule",
    "SOURCE_RECORD",
    "all_public",
    "app_places",
    "check",
    "grade_in_record",
    "grade_of",
    "grade_under",
    "may_receive",
    "parse",
    "places_of",
    "rank",
    "recorded_above",
    "recorded_grade",
    "render",
    "rules_of",
    "set_grade",
    "stated_grade",
    "strictest",
    "with_rule",
]


def places_of(plugins) -> tuple[Place, ...]:
    """The places *plugins* declare, each once."""
    return tuple(dict.fromkeys(place for plugin in plugins for place in plugin.places))


@lru_cache(maxsize=1)
def app_places() -> tuple[Place, ...]:
    """The places of every app this Hub admits (fixed until a restart)."""
    from scitex_sdk.app.api_serve import admitted_plugins

    return places_of(plugin for _ref, plugin in admitted_plugins())


def grade_of(root: Path, relative: str, *, folder: bool = False) -> str:
    """The grade of one project-relative path (a folder: its highest inside)."""
    return shared.grade_of(root, relative, folder=folder, places=app_places())


def grade_under(rules, relative: str, *, folder: bool = False) -> str:
    """The grade *rules* and the apps' places give a path (``None`` rules: closed)."""
    return shared.grade_under(rules, relative, folder=folder, places=app_places())


def all_public(root: Path | None) -> bool:
    """Whether every file of the project at *root* may go to anybody."""
    return shared.all_public(root, places=app_places())


def check(
    root: Path, relative: str, clearance: str, destination: str = ""
) -> Refusal | None:
    """``None`` when an AI cleared for *clearance* may receive the path, else why not."""
    return shared.check(root, relative, clearance, destination, places=app_places())


def set_grade(root: Path, relative: str, grade: str) -> str:
    """Grade one file or folder in the project's grades file; its grade afterwards."""
    return shared.set_grade(root, relative, grade, places=app_places())
