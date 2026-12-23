#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/config/test_i18n_every_marked_text_has_japanese.py
"""Every text marked for translation has a Japanese entry.

Django falls back to the English text without a word when the catalogue has
no entry, so a new sentence appeared in English in the middle of a Japanese
page. On 2026-12-23 there were 547 of them. The sources are read directly (no
database, no ``makemessages``), so the check covers a page nobody renders in a
test.

If this fails: add the text at the end of locale/ja/LC_MESSAGES/django.po.
"""

from __future__ import annotations

import ast
import re
from collections import defaultdict
from fnmatch import fnmatch
from pathlib import Path

import pytest
from babel.messages.pofile import read_po

REPO_ROOT = Path(__file__).resolve().parents[2]
JA_CATALOG = REPO_ROOT / "locale" / "ja" / "LC_MESSAGES" / "django.po"

#: Legal and price texts: their Japanese needs the owner's approval first, so
#: they may be missing here. Take a file off the list once it is approved.
#: Nothing else belongs on this list.
AWAITING_APPROVAL = (
    "*/public_app/legal/*",
    "*/public_app/pricing_attributes.py",
    "*/fundraising.html",
    "*/public_app/funding.py",
    "*/payment_step.html",
    "*/credits_billing.html",
    "*/spend_app/credit_models.py",
)

_COMMENT = re.compile(r"\{#.*?#\}|\{%\s*comment\b.*?\{%\s*endcomment\s*%\}", re.S)
_TRANS = re.compile(
    r"""\{%-?\s*(?:trans|translate)\s+(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')"""
    r"""(?:[^%]*?\bcontext\s+["']([^"']*)["'])?"""
)
_BLOCK = re.compile(
    r"\{%\s*blocktrans(?:late)?\b(.*?)%\}(.*?)"
    r"(?:\{%\s*plural\s*%\}(.*?))?\{%\s*endblocktrans(?:late)?\s*%\}",
    re.S,
)
_BLOCK_CONTEXT = re.compile(r"""\bcontext\s+["']([^"']*)["']""")
_VARIABLE = re.compile(r"\{\{\s*(.*?)\s*\}\}")
_PLAIN_CALLS = {"_", "gettext", "gettext_lazy", "gettext_noop"}
_CONTEXT_CALLS = {"pgettext", "pgettext_lazy", "pgettext_noop"}
_PERCENT_NAME = re.compile(r"%\((\w+)\)[a-z]")
_BRACE_NAME = re.compile(r"\{(\w*)\}")


def _template_texts(source):
    """(context, text, plural) of each trans tag, as Django looks it up."""
    source = _COMMENT.sub("", source)
    for match in _TRANS.finditer(source):
        text, quote = (match[1], '"') if match[1] is not None else (match[2], "'")
        yield match[3], text.replace(f"\\{quote}", quote).replace("%", "%%"), None
    for match in _BLOCK.finditer(source):
        options, *bodies = match.groups()
        if "trimmed" in options:
            bodies = [b and re.sub(r"\s*\n\s*", " ", b.strip()) for b in bodies]
        text, plural = (
            b and _VARIABLE.sub(r"%(\1)s", b.replace("%", "%%")) for b in bodies
        )
        context = _BLOCK_CONTEXT.search(options)
        yield (context[1] if context else None), text, plural


def _python_texts(source):
    """(context, text, plural) of each gettext call with a literal text."""
    if "gettext" not in source:
        return
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", getattr(node.func, "attr", ""))
        texts = [
            arg.value
            for arg in node.args
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
        ]
        if name in _CONTEXT_CALLS and len(texts) >= 2:
            yield texts[0], texts[1], None
        elif name == "ngettext" and len(texts) >= 2:
            yield None, texts[0], texts[1]
        elif name in _PLAIN_CALLS and texts:
            yield None, texts[0], None


def _source_files():
    for root in ("templates", "apps"):
        for path in (REPO_ROOT / root).rglob("*"):
            if path.suffix not in (".html", ".py") or "tests" in path.parts:
                continue
            if "node_modules" in path.parts or not path.is_file():
                continue
            yield path


def _marked_texts():
    """{relative path: {(context, text, plural), ...}} over templates/ and apps/."""
    marked = defaultdict(set)
    for path in _source_files():
        source = path.read_text(encoding="utf-8", errors="replace")
        read = _template_texts if path.suffix == ".html" else _python_texts
        for context, text, plural in read(source):
            if re.search("[A-Za-z]{2}", _PERCENT_NAME.sub("", text)):
                name = path.relative_to(REPO_ROOT).as_posix()
                marked[name].add((context, text, plural))
    return marked


def _awaits_approval(relative_path):
    return any(fnmatch(relative_path, pattern) for pattern in AWAITING_APPROVAL)


def _strings(message):
    value = message.string
    return list(value) if isinstance(value, (tuple, list)) else [value]


def _has_japanese(catalog, context, text, plural):
    entry = catalog.get(text, context=context)
    if entry is None or entry.fuzzy or not all(_strings(entry)):
        return False
    # A counted text is looked up by both its forms: one entry holds both.
    return plural is None or entry.id == (text, plural)


def _missing(catalog, marked):
    missing = {}
    for relative_path, texts in sorted(marked.items()):
        without = [entry[1] for entry in texts if not _has_japanese(catalog, *entry)]
        if without:
            missing[relative_path] = sorted(without)
    return missing


@pytest.fixture(scope="module")
def ja_catalog():
    with JA_CATALOG.open("rb") as handle:
        return read_po(handle, locale="ja", abort_invalid=True)


@pytest.fixture(scope="module")
def marked():
    return _marked_texts()


def test_every_marked_text_has_japanese(ja_catalog, marked):
    # Arrange
    missing = _missing(ja_catalog, marked)
    # Act
    unexpected = {
        path: texts for path, texts in missing.items() if not _awaits_approval(path)
    }
    # Assert
    assert unexpected == {}, "English on Japanese pages; add to locale/ja django.po"


@pytest.mark.parametrize("pattern", AWAITING_APPROVAL)
def test_each_exemption_is_still_needed(ja_catalog, marked, pattern):
    # Arrange
    missing = _missing(ja_catalog, marked)
    # Act
    used = [path for path in missing if fnmatch(path, pattern)]
    # Assert
    assert used, f"nothing is missing under {pattern}: take it off the list"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('{% trans "Save" %}', (None, "Save", None)),
        ("{% translate 'Save' as label %}", (None, "Save", None)),
        (r"{% trans 'It isn\'t' %}", (None, "It isn't", None)),
        ('{% trans "May" context "month" %}', ("month", "May", None)),
        (
            "{% blocktrans %}Hi {{ name }}{% endblocktrans %}",
            (None, "Hi %(name)s", None),
        ),
        (
            "{% blocktrans trimmed %}\n  50%\n  off\n{% endblocktrans %}",
            (None, "50%% off", None),
        ),
        (
            "{% blocktrans count n=n %}one{% plural %}many{% endblocktrans %}",
            (None, "one", "many"),
        ),
    ],
)
def test_template_texts_are_read_as_django_looks_them_up(source, expected):
    # Arrange
    # Act
    found = list(_template_texts(source))
    # Assert
    assert found == [expected]


def test_python_texts_joined_over_lines_are_read():
    # Arrange
    source = 'from x import gettext as _\n_("One "\n  "two")\npgettext("c", "Three")\n'
    # Act
    found = list(_python_texts(source))
    # Assert
    assert found == [(None, "One two", None), ("c", "Three", None)]


def test_japanese_keeps_the_placeholders_of_the_english(ja_catalog):
    """A lost %(name)s drops the value; an invented one breaks the page."""
    # Arrange
    different = []
    # Act
    for message in ja_catalog:
        if not message.id or message.fuzzy or not all(_strings(message)):
            continue
        if "%(month_num)s" in str(message.string):
            continue  # two old date texts that no source uses any more
        ids = message.id if isinstance(message.id, (tuple, list)) else [message.id]
        for pattern in (_PERCENT_NAME, _BRACE_NAME):
            allowed = {name for text in ids for name in pattern.findall(text)}
            needed = set(pattern.findall(ids[-1]))
            for text in _strings(message):
                names = set(pattern.findall(text))
                if not needed <= names <= allowed:
                    different.append((ids[0], text))
    # Assert
    assert different == []


# EOF
