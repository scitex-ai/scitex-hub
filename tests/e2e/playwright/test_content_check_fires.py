#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The positive control: prove the content checks can FAIL.

WHY THIS EXISTS. A gate nobody has watched fail is not a gate. The
screenshot job spent its whole life green while photographing a blank
FigRecipe, a Writer stuck on "Loading..." and a landing hero rendered as
a broken-image placeholder (run 32039805008 on develop, 11 PNGs, all
assertions satisfied). Adding stricter assertions and re-running the same
green job proves nothing at all — the previous assertions were also
"passing".

So every judgement in ``content_check.py`` is exercised here TWICE:

  * against a fixture page built to have the exact defect, which must
    produce a failure message naming it, and
  * against a healthy fixture page, which must produce no message —
    otherwise the gate is merely a machine that always says no, and the
    capture would fail on every page regardless of what it photographed.

NO MOCKS, and none are needed. The defects are real: a real
``ThreadingHTTPServer`` serving a real directory over real HTTP, a real
Chromium loading real HTML, a real 404 for the broken image. The thing
under test is "what does a browser measure on a page like this", and a
mock of a browser cannot answer that — which is why the answer this suite
gives is worth something.

RUNS WHERE THE CAPTURE RUNS. It lives under ``tests/e2e/`` and so is
skipped by the headless gate (``tests/conftest.py``
``pytest_collection_modifyitems``) and collected by anything passing
``--browser``. ``.github/workflows/screenshots.yml`` names this file
alongside the capture on purpose: the run that photographs the product is
the run that re-proves its own gate still bites.
"""

from __future__ import annotations

import base64
import functools
import http.server
import json
import threading

import pytest

from tests.e2e.playwright.conftest import screenshot_test_context
from tests.e2e.playwright.content_check import (
    PAGE_ELEMENT_SIGNALS,
    BrowserProblemLog,
    body_text_problem,
    broken_image_problem,
    empty_container_problem,
    loading_marker_problem,
    nonzero_count_problem,
    read_content_signals,
    stuck_placeholder_problem,
    writer_content_problem,
)
from tests.e2e.playwright.page_ready import (
    ChatStillLoading,
    wait_for_chat_panel,
    wait_for_page_ready,
)
from tests.e2e.playwright.test_capture_screenshots import navigate_product_page

# A real, valid 1x1 PNG. Served over HTTP so the healthy fixture's image
# genuinely loads and reports a non-zero naturalWidth.
REAL_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8"
    "BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

# Enough visible prose to clear MIN_BODY_TEXT_CHARS comfortably, so a test
# about images or mount points is never accidentally a test about text.
PROSE = (
    "SciTeX Hub workspace. Projects, Writer, Scholar, FigRecipe, Tools, "
    "App Store, Cards, Chat and Docs are all reachable from here, and "
    "this paragraph exists so the page has real content to measure."
)

BLANK_PAGE = "<body><span>hi</span></body>"

STUCK_PAGE = (
    "<body><p>%s</p>"
    '<div class="section-selector-wrapper">'
    '<span id="section-selector-text">Loading...</span>'
    "</div></body>" % PROSE
)

BROKEN_IMAGE_PAGE = (
    '<body><p>%s</p><img src="/definitely-not-here.png" '
    'alt="SciTeX Automated Research Demo" width="320" height="180" />'
    "</body>" % PROSE
)

EMPTY_MOUNT_PAGE = (
    "<body><p>%s</p>"
    '<div id="app-mount" class="figrecipe-workspace" '
    'style="width:800px;height:600px"></div></body>' % PROSE
)

ZERO_COUNT_PAGE = (
    '<body><p>%s</p><span id="current-word-count">0</span> words</body>' % PROSE
)

HEALTHY_PAGE = (
    "<body><p>%s</p>"
    '<img src="/real.png" alt="a real image" width="320" height="180" />'
    '<div id="app-mount" style="width:800px;height:600px">'
    '<canvas width="400" height="300"></canvas><p>Figure gallery</p>'
    "</div>"
    '<span id="section-selector-text">Introduction</span>'
    '<span id="current-word-count">1284</span> words'
    "</body>" % PROSE
)

# A broken image and a stuck placeholder, both inside a display:none
# modal. Neither is in the screenshot, so neither may fail the capture.
#
# This is not a hypothetical: the product ships several such modals, each
# with its own "Loading ..." line and placeholder image —
# index_partials/table_preview_modal.html, git_history_modal.html,
# figures_panel.html, tables_panel.html, citations_panel.html. Failing on
# them would make the gate fire on every Writer screenshot forever, which
# is the fastest way to get a gate switched off.
HIDDEN_MODAL_PAGE = (
    "<body><p>%s</p>"
    '<div id="a-modal" style="display:none">'
    '<img src="/also-not-here.png" alt="table preview" />'
    "<span>Loading table data...</span>"
    "</div></body>" % PROSE
)

# THE PAIR THAT PINS THE VISIBILITY TEST.
#
# One template, ONE difference: the wrapper's `display`. Same broken image,
# same alt, same everything else. Hidden must not fail; shown must fail.
# Asserting only one half is what let the original bug through — the first
# version of the probe read
#
#     getClientRects().length > 0 || offsetParent !== null ||
#     getComputedStyle(img).display !== 'none'
#
# whose last clause reads the IMAGE's own computed display, which an
# ancestor's `display:none` does not change. It is 'inline', the OR
# short-circuits true, and the clause added to EXCLUDE hidden images
# admitted every one of them. The visible half still passed, so a control
# set testing only that half would have called the gate healthy while it
# failed the capture on images no reader can see.
_VISIBILITY_PAIR = (
    "<body><p>%s</p>"
    '<div id="wrapper" style="%%s">'
    '<img src="/hidden-or-not.png" alt="a broken thumbnail" '
    'width="320" height="180" />'
    "</div></body>" % PROSE
)
BROKEN_IMAGE_HIDDEN_PAGE = _VISIBILITY_PAIR % "display:none"
BROKEN_IMAGE_SHOWN_PAGE = _VISIBILITY_PAIR % "display:block"

WRITER_SELECTORS = {
    "file_selector": "#section-selector-text",
    "word_count": "#current-word-count",
}
FIGRECIPE_SELECTORS = {"mount": "#app-mount"}


@pytest.fixture
def serve(tmp_path):
    """A REAL local HTTP server over a real directory of real files."""
    (tmp_path / "real.png").write_bytes(REAL_PNG)
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=str(tmp_path)
    )
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = "http://127.0.0.1:%d" % server.server_address[1]

    def _serve(name, html):
        (tmp_path / name).write_text(html, encoding="utf-8")
        return "%s/%s" % (base, name)

    yield _serve
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


@pytest.fixture
def measure(page, serve):
    """Load a fixture page in a real browser and measure it."""

    def _measure(name, html, selectors=None):
        page.goto(serve(name, html))
        page.wait_for_load_state("load")
        # The same short settle the capture uses, for anything that paints
        # a beat after load — including an image resolving to its error.
        page.wait_for_timeout(300)
        return read_content_signals(page, selectors)

    return _measure


# ---------------------------------------------------------------------------
# The defects must be caught
# ---------------------------------------------------------------------------


def test_blank_page_fails_the_body_text_floor(measure):
    # Arrange
    signals = measure("blank.html", BLANK_PAGE)
    # Act
    problem = body_text_problem(signals, "blank fixture")
    # Assert
    assert "below the" in problem, "a near-empty page passed the text floor"


def test_stuck_loading_placeholder_is_caught(measure):
    # Arrange
    signals = measure("stuck.html", STUCK_PAGE)
    # Act
    problem = loading_marker_problem(signals, "stuck fixture")
    # Assert
    assert "Loading..." in problem, "a visible 'Loading...' was not reported"


def test_named_stuck_selector_is_caught(measure):
    # Arrange
    signals = measure("stuck.html", STUCK_PAGE, WRITER_SELECTORS)
    # Act
    problem = stuck_placeholder_problem(signals, "file_selector", "stuck fixture")
    # Assert
    assert "shipped" in problem, "the file selector's default text passed"


def test_broken_image_is_caught(measure):
    # Arrange
    signals = measure("broken.html", BROKEN_IMAGE_PAGE)
    # Act
    problem = broken_image_problem(signals, "broken-image fixture")
    # Assert
    assert "definitely-not-here.png" in problem, "a 404 image passed"


def test_empty_mount_point_is_caught(measure):
    # Arrange
    signals = measure("empty.html", EMPTY_MOUNT_PAGE, FIGRECIPE_SELECTORS)
    # Act
    problem = empty_container_problem(signals, "mount", "empty-mount fixture")
    # Assert
    assert "EMPTY" in problem, "a mounted-but-empty container passed"


def test_zero_word_count_is_caught(measure):
    # Arrange
    signals = measure("zero.html", ZERO_COUNT_PAGE, WRITER_SELECTORS)
    # Act
    problem = nonzero_count_problem(signals, "word_count", "zero-count fixture")
    # Assert
    assert "no positive count" in problem, "a zero word count passed"


def test_absent_element_is_caught(measure):
    # Arrange
    signals = measure("blank.html", BLANK_PAGE, FIGRECIPE_SELECTORS)
    # Act
    problem = empty_container_problem(signals, "mount", "blank fixture")
    # Assert
    assert "not in the DOM" in problem, "a missing mount point passed"


# ---------------------------------------------------------------------------
# Writer: a section is read as a title field or in the editor, never as nothing
# ---------------------------------------------------------------------------


def writer_page(section, model, *, field=None, code=None):
    """A Writer page: *model* is loaded, *field* or *code* is what one sees.

    ``None`` leaves the element out, ``""`` shows it empty.
    """
    form = editor = ""
    if field is not None:
        form = (
            '<div class="front-matter-form"><textarea class="front-matter-input" '
            'placeholder="Sleep and reaction time">%s</textarea></div>' % field
        )
    if code is not None:
        editor = (
            '<div class="monaco-editor"><div class="view-lines" '
            'style="width:600px;height:200px">%s</div></div>' % code
        )
    return """<body><p>%s</p>
<div id="section-tabs"><select class="writer-section-select">
<option value="00_shared/%s">Section</option></select></div>
<span id="current-file">%s</span><span id="word-count">12</span>
%s<div id="editor-container">%s</div>
<script>window.monaco = {editor: {getModels: () => [{getValue: () => %s}]}};</script>
</body>""" % (PROSE, section, section, form, editor, json.dumps(model))


TITLE_TEX = "\\title{Strength of two alloys}"
ABSTRACT_TEX = "We compared the strength of two alloys."
WRITER_READS = {
    "title in its field": ("title.tex", TITLE_TEX, {"field": "Strength of two alloys"}),
    "title in the editor": ("title.tex", TITLE_TEX, {"code": TITLE_TEX}),
    "abstract in the editor": ("abstract.tex", ABSTRACT_TEX, {"code": ABSTRACT_TEX}),
}
WRITER_SHOWS_NOTHING = {
    "empty title field": ("title.tex", "\\title{}", {"field": ""}),
    "a field with another text": ("title.tex", TITLE_TEX, {"field": "Something else"}),
    "neither field nor editor": ("title.tex", TITLE_TEX, {}),
    "empty editor": ("abstract.tex", ABSTRACT_TEX, {"code": ""}),
    "editor still loading": ("abstract.tex", "% Loading...", {"code": "% Loading..."}),
}


def _writer_problem(measure, case, **how):
    section, model, seen = case
    html = writer_page(section, model, **seen)
    signals = measure("writer.html", html, PAGE_ELEMENT_SIGNALS["/apps/writer/"])
    return writer_content_problem(signals, "writer fixture", **how)


@pytest.mark.parametrize("case", WRITER_READS.values(), ids=WRITER_READS)
def test_a_writer_section_that_can_be_read_passes(measure, case):
    # Arrange
    expected = ""
    # Act
    problem = _writer_problem(measure, case)
    # Assert
    assert problem == expected


@pytest.mark.parametrize(
    "case", WRITER_SHOWS_NOTHING.values(), ids=WRITER_SHOWS_NOTHING
)
def test_a_writer_page_that_shows_nothing_fails(measure, case):
    # Arrange
    where = "writer fixture"
    # Act
    problem = _writer_problem(measure, case)
    # Assert
    assert problem.startswith(where)


def test_the_title_field_is_not_taken_for_the_editor(measure):
    # Arrange
    case = WRITER_READS["title in its field"]
    # Act
    problem = _writer_problem(measure, case, in_editor=True)
    # Assert
    assert "editor_content" in problem


# ---------------------------------------------------------------------------
# ...and a healthy page must pass, or the gate is just a machine saying no
# ---------------------------------------------------------------------------


@pytest.fixture
def healthy(measure):
    """One measurement of the healthy fixture, shared by the checks below."""
    selectors = dict(WRITER_SELECTORS, **FIGRECIPE_SELECTORS)
    return measure("healthy.html", HEALTHY_PAGE, selectors)


def test_healthy_page_clears_the_body_text_floor(healthy):
    # Arrange
    where = "healthy fixture"
    # Act
    problem = body_text_problem(healthy, where)
    # Assert
    assert problem == "", problem


def test_healthy_page_has_no_loading_markers(healthy):
    # Arrange
    where = "healthy fixture"
    # Act
    problem = loading_marker_problem(healthy, where)
    # Assert
    assert problem == "", problem


def test_healthy_page_has_no_broken_images(healthy):
    # Arrange
    where = "healthy fixture"
    # Act
    problem = broken_image_problem(healthy, where)
    # Assert
    assert problem == "", problem


def test_healthy_page_has_a_filled_mount(healthy):
    # Arrange
    where = "healthy fixture"
    # Act
    problem = empty_container_problem(healthy, "mount", where)
    # Assert
    assert problem == "", problem


def test_healthy_page_has_a_resolved_selector(healthy):
    # Arrange
    where = "healthy fixture"
    # Act
    problem = stuck_placeholder_problem(healthy, "file_selector", where)
    # Assert
    assert problem == "", problem


def test_healthy_page_has_a_positive_word_count(healthy):
    # Arrange
    where = "healthy fixture"
    # Act
    problem = nonzero_count_problem(healthy, "word_count", where)
    # Assert
    assert problem == "", problem


# ---------------------------------------------------------------------------
# ...and neither may a defect that is not in the picture
# ---------------------------------------------------------------------------


@pytest.fixture
def hidden_modal(measure):
    """One measurement of a page whose only defects are display:none."""
    return measure("modal.html", HIDDEN_MODAL_PAGE)


def test_broken_image_inside_a_hidden_modal_is_not_a_failure(hidden_modal):
    # Arrange
    where = "hidden-modal fixture"
    # Act
    problem = broken_image_problem(hidden_modal, where)
    # Assert
    assert problem == "", problem


def test_loading_text_inside_a_hidden_modal_is_not_a_failure(hidden_modal):
    # Arrange
    where = "hidden-modal fixture"
    # Act
    problem = loading_marker_problem(hidden_modal, where)
    # Assert
    assert problem == "", problem


# ---------------------------------------------------------------------------
# The pair: one markup, one difference, both halves asserted
# ---------------------------------------------------------------------------


def test_broken_image_under_a_hidden_ancestor_does_not_fail(measure):
    # Arrange
    signals = measure("pair-hidden.html", BROKEN_IMAGE_HIDDEN_PAGE)
    # Act
    problem = broken_image_problem(signals, "hidden half of the pair")
    # Assert
    assert problem == "", problem


def test_the_same_broken_image_shown_does_fail(measure):
    # Arrange
    signals = measure("pair-shown.html", BROKEN_IMAGE_SHOWN_PAGE)
    # Act
    problem = broken_image_problem(signals, "shown half of the pair")
    # Assert
    assert "hidden-or-not.png" in problem, "a visible broken image passed"


# ---------------------------------------------------------------------------
# The browser's own complaints must reach the report
# ---------------------------------------------------------------------------


@pytest.fixture
def problems_for(page, serve):
    """Load a page with a BrowserProblemLog attached, return what it saw."""

    def _problems_for(name, html):
        log = BrowserProblemLog()
        log.attach(page)
        page.goto(serve(name, html))
        page.wait_for_load_state("load")
        page.wait_for_timeout(300)
        return log.drain()

    return _problems_for


def test_a_failed_request_reaches_the_report(problems_for):
    """The 404 the page suffered must be recorded, not inferred later.

    This is the channel that would have named run 32056013931's HTTP 500
    on every /static/vite/*.js at the moment of capture, instead of
    costing a separate CI round trip to discover.
    """
    # Arrange
    problems = problems_for("prob-broken.html", BROKEN_IMAGE_PAGE)
    # Act
    matching = [p for p in problems if "404" in p and "definitely-not-here" in p]
    # Assert
    assert matching, problems


def test_a_clean_page_reports_no_browser_errors(problems_for):
    # Arrange
    problems = problems_for("prob-clean.html", HEALTHY_PAGE)
    # Act
    count = len(problems)
    # Assert
    assert count == 0, problems


def test_product_navigation_returns_at_response_commit():
    """A stalled optional resource cannot block the product-readiness checks."""

    class RecordingPage:
        def __init__(self):
            self.call = None

        def goto(self, route, **kwargs):
            self.call = (route, kwargs)
            return "response"

    page = RecordingPage()

    response = navigate_product_page(page, "/apps/figrecipe/")

    assert response == "response"
    assert page.call == (
        "/apps/figrecipe/",
        {"wait_until": "commit", "timeout": 15_000},
    )


def test_screenshot_readiness_does_not_wait_for_global_load():
    class RecordingPage:
        def __init__(self):
            self.calls = []

        def wait_for_load_state(self, state):
            raise AssertionError(f"global {state!r} wait is forbidden")

        def wait_for_function(self, expression, **kwargs):
            self.calls.append(("function", expression, kwargs))

        def evaluate(self, expression):
            return False  # no agent panel is loading

        def wait_for_timeout(self, timeout):
            self.calls.append(("timeout", timeout))

    page = RecordingPage()

    wait_for_page_ready(page, wait_for_load=False)

    assert [kind for kind, *_rest in page.calls] == ["function", "timeout"]


CHAT_LINE_PAGE = (
    "<body><p data-dock-chat-loading %s>Loading the assistant…</p><script>"
    "setTimeout(() => { %s }, 700)</script></body>"
)
GOES_AWAY = "document.querySelector('p').hidden = true"


@pytest.mark.parametrize(
    "hidden, later", [("", GOES_AWAY), ("hidden", "")], ids=["goes away", "closed"]
)
def test_the_wait_ends_with_the_panels_loading_line(page, hidden, later):
    # Arrange
    page.set_content(CHAT_LINE_PAGE % (hidden, later))
    # Act
    wait_for_chat_panel(page, limit_ms=5_000)
    # Assert
    assert not page.locator("[data-dock-chat-loading]").is_visible()


def test_a_loading_line_that_stays_fails_and_says_how_long(page):
    # Arrange
    page.set_content(CHAT_LINE_PAGE % ("", ""))
    # Act
    refusal = pytest.raises(
        ChatStillLoading, match=r"loading after 1\.\d s \(limit 1 s"
    )
    # Assert
    with refusal:
        wait_for_chat_panel(page, limit_ms=1_000)


def test_screenshot_context_blocks_service_worker_navigation_cache():
    class RecordingContext:
        def set_default_timeout(self, timeout):
            self.timeout = timeout

        def close(self):
            pass

    class RecordingBrowser:
        def __init__(self):
            self.options = None
            self.context = RecordingContext()

        def new_context(self, **options):
            self.options = options
            return self.context

    browser = RecordingBrowser()
    fixture = screenshot_test_context.__wrapped__(
        browser,
        "http://127.0.0.1:8000",
        "/tmp/synthetic-user-state.json",
    )

    next(fixture)
    fixture.close()

    # The context opts out of service-worker-driven navigation caching.
    assert browser.options["service_workers"] == "block"
    assert browser.options["storage_state"] == "/tmp/synthetic-user-state.json"


# EOF
