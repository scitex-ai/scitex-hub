#!/usr/bin/env python3
"""No ``:has()`` on <html>, <body> or a page-level layout container.

Live Paper perf audit, 2026-12-06: ``html:has(> body > .site-dock...)`` and its
``body:has(...)`` siblings made the browser re-check the style of the whole
document on every DOM change. A PDF.js text layer inserts thousands of spans,
so 16 pages took 392 s to get their text (1 s on a blank page), scrolling ran
at 0.6 fps and the agent panel answered after 14-33 s. With those rules
replaced by classes the owning code sets (``html.stx-site-dock-docked``,
``body.browse-page``, ...) the same page built in under 10 s.

A ``:has()`` deep inside a component (a card, a menu, a dialog) is fine: only
its own small subtree can change its answer. This test fails when the element
carrying ``:has()`` is the document root, <body>, or a container that wraps a
page's whole content, and when a bare ``:has()`` has no compound at all
(which matches <html> too). Use a class or attribute set by the owning
template or script instead.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.conf import settings

ROOT = Path(settings.BASE_DIR)

#: Where hub CSS lives. Templates contribute their inline <style> blocks.
CSS_GLOBS = ("static/**/*.css", "apps/**/static/**/*.css")
TEMPLATE_GLOBS = ("templates/**/*.html", "apps/**/templates/**/*.html")
#: Third-party, generated or archived files are not hub-authored CSS.
EXCLUDED_PARTS = {
    "vendor",
    "node_modules",
    "staticfiles",
    "dist",
    "vite",
    "_sphinx_html",
}
EXCLUDED_SUFFIXES = (".min.css",)

#: The element a ``:has()`` is attached to must not be one of these: each one
#: is an ancestor of (nearly) the whole page, so any DOM change re-checks it.
PAGE_LEVEL = re.compile(
    r"""^(?:html|body|:root|main)$
      | ^\#(?:main-content|workspace-three-col)$
      | ^\.(?:workspace-three-col|workspace-layout|workspace-main|ws-module-pane)$
      | ^\[role=["']?main["']?\]$""",
    re.X,
)
SIMPLE = re.compile(
    r"""\#[\w-]+ | \.[\w-]+ | \[[^\]]*\] | :{1,2}[\w-]+ | [a-zA-Z][\w-]* | \*""",
    re.X,
)


def _hub_css_sources():
    for pattern in CSS_GLOBS:
        for path in sorted(ROOT.glob(pattern)):
            if EXCLUDED_PARTS & set(path.relative_to(ROOT).parts):
                continue
            if path.name.endswith(EXCLUDED_SUFFIXES):
                continue
            yield path, path.read_text(encoding="utf-8", errors="ignore")
    for pattern in TEMPLATE_GLOBS:
        for path in sorted(ROOT.glob(pattern)):
            if EXCLUDED_PARTS & set(path.relative_to(ROOT).parts):
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            blocks = re.findall(r"<style\b[^>]*>(.*?)</style>", text, re.S | re.I)
            if blocks:
                yield path, "\n".join(blocks)


def _selectors(css: str):
    """Every selector (text before ``{``) that contains ``:has(``."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for prelude in re.findall(r"([^{}]+)\{", css):
        if ":has(" in prelude and not prelude.lstrip().startswith("@"):
            yield " ".join(prelude.split())


def _compound_before(selector: str, index: int) -> str:
    """The compound selector that ``:has(`` at ``index`` belongs to."""
    depth = 0
    i = index - 1
    while i >= 0:
        ch = selector[i]
        if ch == ")":
            depth += 1
        elif ch == "(":
            if depth == 0:
                return _enclosing_compound(selector, i)
            depth -= 1
        elif depth == 0 and (ch.isspace() or ch in ">+~,"):
            before = selector[:i].rstrip()
            if before.endswith("(") and not selector[i:index].strip():
                # `:not( :has(...))`: whitespace inside a functional pseudo.
                return _enclosing_compound(selector, len(before) - 1)
            break
        i -= 1
    return selector[i + 1 : index]


def _enclosing_compound(selector: str, paren: int) -> str:
    """Inside ``:not(...)``/``:is(...)`` the element is the enclosing compound's."""
    start = paren
    while start > 0 and (selector[start - 1].isalnum() or selector[start - 1] in "-_"):
        start -= 1
    while start > 0 and selector[start - 1] == ":":
        start -= 1
    return _compound_before(selector, start)


def _strip_functional(compound: str) -> str:
    """Drop ``:not(...)``/``:is(...)`` arguments: only the element itself counts."""
    out, depth = [], 0
    for ch in compound:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def ancestor_has_violations(selector: str) -> list[str]:
    """The compounds in ``selector`` whose ``:has()`` sits on a page-level element."""
    found = []
    for match in re.finditer(r":has\(", selector):
        compound = _strip_functional(_compound_before(selector, match.start()))
        parts = SIMPLE.findall(compound)
        if not parts or any(PAGE_LEVEL.match(part) for part in parts):
            found.append(compound or "(bare :has)")
    return found


FLAGGED = [
    "html:has(> body > .site-dock:not(.site-dock--floating))",
    "body:has(.browse-container) #main-content",
    ":root:has(.global-header.collapsed) .landing-section-nav",
    "body.workspace-page .workspace-layout:has(#app-launcher)",
    ":has(.x) .y",
    "main:has(.pdf)",
    "body:not(:has(.x))",
]
SPARED = [
    ".site-dock:has(:focus-visible)",
    ".appmaker-starter:has(input:checked)",
    ".global-header:has(.mobile-header-menu.open) ~ .header-collapse-toggle",
    "html.stx-site-dock-docked :where(main, .panel-body)",
    ".launcher:not(:has(.x))",
]


@pytest.mark.parametrize("selector", FLAGGED)
def test_the_checker_flags_has_on_a_page_level_element(selector):
    # Arrange
    expected = True
    # Act
    flagged = bool(ancestor_has_violations(selector))
    # Assert
    assert flagged is expected


@pytest.mark.parametrize("selector", SPARED)
def test_the_checker_spares_has_inside_a_component(selector):
    # Arrange
    expected = False
    # Act
    flagged = bool(ancestor_has_violations(selector))
    # Assert
    assert flagged is expected


def test_no_hub_css_anchors_has_on_the_page_root_or_layout_containers():
    # Arrange
    sources = list(_hub_css_sources())
    # Act
    offenders = [
        f"{path.relative_to(ROOT)}: {selector}"
        for path, css in sources
        for selector in _selectors(css)
        if ancestor_has_violations(selector)
    ]
    # Assert
    assert offenders == [], (
        "`:has()` on html/body/:root or a page-level container makes every DOM "
        "change re-check the whole page (Live Paper: 392 s instead of 1 s). Set "
        "a class from the owning template/script instead:\n" + "\n".join(offenders)
    )
