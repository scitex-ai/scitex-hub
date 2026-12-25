"""Every tool copy button goes through one helper that tells the truth.

Several tools wrote to the clipboard and then said "Copied" without waiting
for the answer, so a refused copy still read "Copied" (and left an unhandled
rejection behind). They now all call ``window.stxCopy`` from
``static/tools_app/js/tool-page.js``, which says "Copy failed" on refusal.
The browser test ``tests/e2e/playwright/test_tool_copy_feedback.py`` forces a
refused clipboard on each page; these checks keep new code on the helper.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
TEMPLATES = ROOT / "apps/workspace/tools_app/templates/tools_app/tools"
HELPER = ROOT / "apps/workspace/tools_app/static/tools_app/js/tool-page.js"
VITE_TS = ROOT / "apps/infra/public_app/static/public_app/ts/tools"

#: Bookmarklet pages: their copy code runs on someone else's page, not ours.
BOOKMARKLETS = {"scrape-citations.html", "inspect-html-element.html"}
PAGES = sorted(
    p.name
    for p in TEMPLATES.glob("*.html")
    if not p.name.startswith("_") and p.name != "tool_embed_base.html"
)
#: Pages with a copy button, and the helper calls they must make.
COPY_PAGES = {
    "format-json.html": 1,
    "render-md.html": 2,
    "diff-texts.html": 1,
    "concat-repo.html": 1,
    "transcribe-audio.html": 1,
    "extract-pdf.html": 1,
    "convert-docx-to-latex.html": 1,
    "pick-color.html": 1,
}


@pytest.mark.parametrize("name", [p for p in PAGES if p not in BOOKMARKLETS])
def test_no_tool_page_writes_to_the_clipboard_itself(name):
    # Arrange
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    # Act
    direct = re.findall(r"navigator\.clipboard|execCommand\(\s*['\"]copy", text)
    # Assert
    assert direct == []


@pytest.mark.parametrize("name,calls", sorted(COPY_PAGES.items()))
def test_each_copy_button_uses_the_shared_helper(name, calls):
    # Arrange
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    # Act
    found = len(re.findall(r"\bstxCopy\(", text))
    # Assert
    assert found == calls


def test_the_helper_reports_failure_and_never_rethrows():
    # Arrange
    js = HELPER.read_text(encoding="utf-8")
    # Act
    facts = (
        "window.stxCopy" in js,
        '"Copy failed"' in js,
        re.search(r"^\s*throw\b", js, re.M) is None,
        "clip.writeText = " not in js,
    )
    # Assert
    assert facts == (True, True, True, True)


@pytest.mark.parametrize(
    "template,source",
    [
        ("view-image.html", "view-image.ts"),
        ("view-plot.html", "view-plot/index.ts"),
        ("render-mmd.html", "render-mmd.ts"),
    ],
)
def test_vite_module_pages_opt_into_the_dead_click_check(template, source):
    # Arrange
    page = (TEMPLATES / template).read_text(encoding="utf-8")
    script = (VITE_TS / source).read_text(encoding="utf-8")
    # Act
    opted = ("data-stx-needs-js" in page, "data-stx-ready" in script)
    # Assert
    assert opted == (True, True)
