#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/config/test_i18n_notices_are_marked.py
"""Every notice (``messages.success(request, ...)``) is marked for translation.

A Japanese user pressed a button and read the answer in English: 274 notices
held a plain text or an f-string (2026-12-23). An f-string inside ``_()`` is no
better: the text is filled in before the lookup, so it is never found.

If this fails: ``_("Project “%(name)s” deleted") % {"name": name}``, ``ngettext``
for a count, and the Japanese in locale/ja/LC_MESSAGES/django.po (which
test_i18n_every_marked_text_has_japanese.py asks for).
"""

from __future__ import annotations

import ast
import re
from collections import defaultdict
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

_LEVELS = {"debug", "info", "success", "warning", "error"}
_MARKS = {
    "_",
    "gettext",
    "gettext_lazy",
    "ngettext",
    "ngettext_lazy",
    "pgettext",
    "pgettext_lazy",
    "npgettext",
}
#: Calls that hand their first argument on: the text in it is what is shown.
_WRAPPERS = {"format_html", "format_lazy", "mark_safe", "str"}


def _name(func):
    return getattr(func, "id", getattr(func, "attr", ""))


def _has_words(text):
    return re.search("[A-Za-z]{2}", text) is not None


def _is_plain(node, assigned, seen=frozenset()):
    """Whether ``node`` puts English into the notice without a lookup."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str) and _has_words(node.value)
    if isinstance(node, ast.JoinedStr):
        return any(_is_plain(part, assigned, seen) for part in node.values)
    if isinstance(node, ast.IfExp):
        return any(_is_plain(n, assigned, seen) for n in (node.body, node.orelse))
    if isinstance(node, ast.BoolOp):
        return any(_is_plain(n, assigned, seen) for n in node.values)
    if isinstance(node, ast.BinOp):
        # The right side of ``%`` holds the values, not the text.
        sides = [node.left] if isinstance(node.op, ast.Mod) else [node.left, node.right]
        return any(_is_plain(n, assigned, seen) for n in sides)
    if isinstance(node, ast.Call):
        if _name(node.func) in _MARKS:
            return any(isinstance(arg, ast.JoinedStr) for arg in node.args)
        if _name(node.func) == "format" and isinstance(node.func, ast.Attribute):
            return _is_plain(node.func.value, assigned, seen)
        if _name(node.func) in _WRAPPERS and node.args:
            return _is_plain(node.args[0], assigned, seen)
        return False
    if isinstance(node, ast.Name) and node.id not in seen:
        return any(
            _is_plain(value, assigned, seen | {node.id}) for value in assigned[node.id]
        )
    return False


def _plain_notices(source):
    """(line, code) of each notice in ``source`` that is not marked."""
    tree = ast.parse(source)
    assigned = defaultdict(list)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assigned[target.id].append(node.value)
    found = []
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "messages"
        ):
            continue
        if node.func.attr in _LEVELS:
            position = 1
        elif node.func.attr == "add_message":
            position = 2
        else:
            continue
        texts = node.args[position : position + 1] or [
            keyword.value for keyword in node.keywords if keyword.arg == "message"
        ]
        if any(_is_plain(text, assigned) for text in texts):
            found.append((node.lineno, ast.unparse(node)))
    return found


def _view_files():
    for path in sorted((REPO_ROOT / "apps").rglob("*.py")):
        if not {"tests", "migrations", "node_modules"} & set(path.parts):
            yield path


def test_every_notice_is_marked_for_translation():
    # Arrange
    plain = {}
    # Act
    for path in _view_files():
        source = path.read_text(encoding="utf-8")
        found = _plain_notices(source) if "messages." in source else []
        if found:
            plain[path.relative_to(REPO_ROOT).as_posix()] = found
    # Assert
    assert plain == {}, "English notices; mark them with gettext"


@pytest.mark.parametrize(
    "call",
    [
        'messages.success(request, "Saved the file.")',
        'messages.success(request, "Saved")',
        'messages.error(request, f"Could not save {name}")',
        'messages.error(request, _(f"Could not save {name}"))',
        'messages.info(request, "Saved %s" % name)',
        'messages.info(request, "Saved {}".format(name))',
        'messages.info(request, "Saved " + name)',
        'messages.info(request, _("Saved") if ok else "Not saved")',
        'messages.info(request, reason or "Not saved")',
        'messages.success(request, format_html("Saved <b>{}</b>", name))',
        'messages.add_message(request, messages.INFO, "Saved")',
        'messages.success(request, message="Saved")',
        'TEXT = "Saved"\nmessages.success(request, TEXT)',
    ],
)
def test_a_plain_notice_is_found(call):
    # Arrange
    # Act
    found = _plain_notices(call)
    # Assert
    assert len(found) == 1


@pytest.mark.parametrize(
    "call",
    [
        'messages.success(request, _("Saved the file."))',
        'messages.success(request, gettext("Saved %(name)s") % {"name": "my file"})',
        'messages.success(request, ngettext("%(n)d file", "%(n)d files", n) % {"n": n})',
        'messages.success(request, format_html(_("Saved <b>{name}</b>"), name=name))',
        'messages.error(request, f"{username}: {reason}")',
        "messages.error(request, exc.message)",
        'TEXT = gettext_lazy("Saved")\nmessages.success(request, TEXT)',
        'messages.get_messages("not a notice")',
    ],
)
def test_a_marked_notice_is_left_alone(call):
    # Arrange
    # Act
    found = _plain_notices(call)
    # Assert
    assert found == []


# EOF
