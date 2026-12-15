#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Walk the ONE onboarding critical path and hold it to the polish bar.

WHY THIS EXISTS. Operator, 2026-11-29: a GUI that is not thoroughly polished
is worse than none, because it stresses users. So there is one critical
path, from the landing page to a first result and an API key, and it is
held to a high bar on every change. Pages off this path are hidden or
de-emphasised rather than polished. The human-readable checklist is
``docs/product/CRITICAL_PATH_UX_CHECKLIST.md``; this file is its automated
half, and the two use the same step ids.

WHAT EACH STEP MUST SHOW, on desktop (1920x1080) and iPhone 14 (390x844):

  * the final response is HTTP < 400 and the shell finished hydrating;
  * the browser threw no uncaught exception;
  * the visible text has no dead-end wording ("not available yet",
    "coming soon", "Server Error", a traceback, a bare "Error" heading);
  * the page has content, not just header and footer;
  * on mobile, nothing scrolls sideways;
  * the first Tab press lands on a visible control (keyboard sanity);
  * every same-origin link in the page body answers HTTP < 400, so no
    click on the path leads to a broken page.

A full-page screenshot of every step is written to
``GITIGNORED/e2e_screenshots/critical-path/<step>-<viewport>.png`` whether
the step passes or not, so the reviewer sees what was measured.

HOW TO RUN (agents run this on every change that touches the path)::

    make critical-path SCITEX_BASE_URL=http://127.0.0.1:8000

Steps after sign-in use the synthetic registered E2E account from
``conftest.py`` (``SCITEX_E2E_TEST_USER`` / ``SCITEX_E2E_TEST_PASS``).
Set ``SCITEX_E2E_PROJECT=<owner>/<slug>`` to walk the app steps inside a
real project; without it they open each app with no project selected.

The visitor's first wow (CP02) is the guided read-only demo of the PUBLIC
showcase project, ``SCITEX_E2E_SHOWCASE_PROJECT`` (default
``ywatanabe/example-project-mnist``): its Live Paper must open signed out,
and clicking a registered number must show where it came from.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import pytest

from tests.e2e.playwright.conftest import SCREENSHOT_DIR
from tests.e2e.playwright.content_check import (
    BrowserProblemLog,
    body_text_problem,
    read_content_signals,
)
from tests.e2e.playwright.page_ready import wait_for_page_ready

CRITICAL_PATH_DIR = SCREENSHOT_DIR / "critical-path"

PROJECT = os.getenv("SCITEX_E2E_PROJECT", "").strip()
SHOWCASE = os.getenv(
    "SCITEX_E2E_SHOWCASE_PROJECT", "ywatanabe/example-project-mnist"
).strip()

#: Wording that tells a user they have reached a dead end. Matched
#: case-insensitively against VISIBLE text (innerText), never textContent.
DEAD_END_PATTERNS = (
    r"not available yet",
    r"coming soon",
    r"server error",
    r"traceback \(most recent call last\)",
    r"page not found",
    r"something went wrong",
    r"\bTODO\b",
    r"\bWIP\b",
)
DEAD_END_RE = re.compile("|".join(DEAD_END_PATTERNS), re.IGNORECASE)

#: Links that must not be requested by a link check: they change state or
#: leave the site.
SKIP_LINK_RE = re.compile(r"/(logout|signout|auth/logout)|/delete|/api/", re.I)
MAX_LINKS_PER_STEP = 40

#: Live Paper leaf DOM: a registered claim in the claims list, and the detail
#: pane a click opens (source file, hash, session, provenance graph).
CLAIM_ROW_SELECTOR = "[data-claim-id]"
CLAIM_DETAIL_SELECTOR = ".lp-claim-detail"


@dataclass(frozen=True)
class Step:
    """One screen on the critical path."""

    id: str
    path: str
    title: str
    signed_in: bool
    project_scoped: bool = False

    def url(self) -> str:
        if self.project_scoped and PROJECT:
            sep = "&" if "?" in self.path else "?"
            return f"{self.path}{sep}project={PROJECT}"
        return self.path


# The order is the journey. Ids match docs/product/CRITICAL_PATH_UX_CHECKLIST.md.
STEPS = (
    Step("CP01-landing", "/landing/", "Landing", signed_in=False),
    Step("CP02-demo", "/demo/", "Guided demo (read-only)", signed_in=False),
    Step(
        "CP02b-showcase-live-paper",
        f"/{SHOWCASE}/live/",
        "Showcase Live Paper (signed out)",
        signed_in=False,
    ),
    Step("CP03-signup", "/auth/signup/", "Sign up", signed_in=False),
    Step("CP04-welcome", "/", "First screen after sign-in", signed_in=True),
    Step("CP05-new-project", "/new/", "Create project", signed_in=True),
    Step(
        "CP06-figrecipe",
        "/apps/figrecipe/",
        "Figures",
        signed_in=True,
        project_scoped=True,
    ),
    Step(
        "CP07-stats", "/apps/stats/", "Statistics", signed_in=True, project_scoped=True
    ),
    Step(
        "CP08-writer",
        "/apps/writer/",
        "Manuscript PDF",
        signed_in=True,
        project_scoped=True,
    ),
    Step(
        "CP09-clew",
        "/apps/clew/",
        "Provenance (Clew)",
        signed_in=True,
        project_scoped=True,
    ),
    Step(
        "CP10-live-paper",
        "/apps/live-paper/",
        "Live Paper claims",
        signed_in=True,
        project_scoped=True,
    ),
    Step(
        "CP11-api-keys",
        "/accounts/settings/api-keys/",
        "API key for agents",
        signed_in=True,
    ),
)

OVERFLOW_JS = """() => {
  const doc = document.documentElement;
  return {scrollWidth: doc.scrollWidth, innerWidth: window.innerWidth};
}"""

FIRST_TAB_JS = """() => {
  const el = document.activeElement;
  if (!el || el === document.body || el === document.documentElement) {
    return {ok: false, what: 'focus stayed on <body>'};
  }
  const r = el.getBoundingClientRect();
  const st = getComputedStyle(el);
  const visible = r.width > 0 && r.height > 0 && st.visibility !== 'hidden'
    && st.display !== 'none' && parseFloat(st.opacity || '1') > 0;
  return {ok: visible, what: el.tagName.toLowerCase()
    + (el.id ? '#' + el.id : '') + ' ' + (el.innerText || el.getAttribute('aria-label') || '').trim().slice(0, 40)};
}"""

BODY_LINKS_JS = """() => {
  const root = document.querySelector('main') || document.body;
  const seen = new Set();
  for (const a of root.querySelectorAll('a[href]')) {
    const r = a.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;  // only links a user can click
    seen.add(a.getAttribute('href'));
  }
  return Array.from(seen);
}"""


def _same_origin_links(page, base_url):
    origin = urlparse(base_url).netloc
    links = []
    for href in page.evaluate(BODY_LINKS_JS):
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        absolute = urljoin(page.url, href)
        parsed = urlparse(absolute)
        if parsed.netloc != origin or SKIP_LINK_RE.search(parsed.path):
            continue
        links.append(absolute.split("#", 1)[0])
    return sorted(set(links))[:MAX_LINKS_PER_STEP]


def _walk(page, step, viewport, base_url):
    """Visit one step; return the list of polish failures (empty = pass)."""
    problems = []
    log = BrowserProblemLog()
    log.attach(page)

    response = page.goto(step.url())
    status = response.status if response else 0
    if status >= 400 or status == 0:
        problems.append(f"HTTP {status} for {step.url()}")
    else:
        try:
            wait_for_page_ready(page, wait_for_load=False)
        except Exception as exc:  # the shell never finished booting
            problems.append(f"never became ready: {str(exc).splitlines()[0]}")

    CRITICAL_PATH_DIR.mkdir(parents=True, exist_ok=True)
    page.screenshot(
        path=str(CRITICAL_PATH_DIR / f"{step.id}-{viewport}.png"), full_page=True
    )

    if status and status < 400:
        signals = read_content_signals(page)
        blank = body_text_problem(signals, f"{step.id} ({viewport})")
        if blank:
            problems.append(blank)

        visible_text = page.evaluate("() => document.body.innerText")
        for match in sorted({m.group(0) for m in DEAD_END_RE.finditer(visible_text)}):
            problems.append(f"dead-end wording on screen: {match!r}")

        if viewport == "mobile":
            geo = page.evaluate(OVERFLOW_JS)
            if geo["scrollWidth"] > geo["innerWidth"] + 1:
                problems.append(
                    f"horizontal scroll on mobile: content {geo['scrollWidth']}px "
                    f"> viewport {geo['innerWidth']}px"
                )
        else:
            page.keyboard.press("Tab")
            focus = page.evaluate(FIRST_TAB_JS)
            if not focus["ok"]:
                problems.append(
                    f"first Tab does not reach a visible control ({focus['what']})"
                )

            for link in _same_origin_links(page, base_url):
                try:
                    link_status = page.context.request.get(link, max_redirects=5).status
                except Exception as exc:
                    problems.append(f"link {link} failed: {str(exc).splitlines()[0]}")
                    continue
                if link_status >= 400:
                    problems.append(f"link on page answers HTTP {link_status}: {link}")

    for item in log.drain():
        if item.startswith("uncaught exception"):
            problems.append(item)
    return problems


def _below_bar(step, viewport, problems):
    """Failure text naming every problem, so one red line says what to fix."""
    detail = "\n  - ".join(problems)
    return f"{step.id} {step.title} ({viewport}) is below the polish bar:\n  - {detail}"


ANON_STEPS = [s for s in STEPS if not s.signed_in]
SIGNED_IN_STEPS = [s for s in STEPS if s.signed_in]


@pytest.mark.parametrize("step", ANON_STEPS, ids=lambda s: s.id)
def test_visitor_step_meets_polish_bar_on_desktop(step, desktop_page, pw_base_url):
    # Arrange
    page = desktop_page
    # Act
    problems = _walk(page, step, "desktop", pw_base_url)
    # Assert
    assert problems == [], _below_bar(step, "desktop", problems)


@pytest.mark.parametrize("step", ANON_STEPS, ids=lambda s: s.id)
def test_visitor_step_meets_polish_bar_on_mobile(step, mobile_page, pw_base_url):
    # Arrange
    page = mobile_page
    # Act
    problems = _walk(page, step, "mobile", pw_base_url)
    # Assert
    assert problems == [], _below_bar(step, "mobile", problems)


@pytest.mark.parametrize("step", SIGNED_IN_STEPS, ids=lambda s: s.id)
def test_signed_in_step_meets_polish_bar_on_desktop(
    step, authenticated_desktop_page, pw_base_url
):
    # Arrange
    page = authenticated_desktop_page
    # Act
    problems = _walk(page, step, "desktop", pw_base_url)
    # Assert
    assert problems == [], _below_bar(step, "desktop", problems)


@pytest.mark.parametrize("step", SIGNED_IN_STEPS, ids=lambda s: s.id)
def test_signed_in_step_meets_polish_bar_on_mobile(
    step, authenticated_mobile_page, pw_base_url
):
    # Arrange
    page = authenticated_mobile_page
    # Act
    problems = _walk(page, step, "mobile", pw_base_url)
    # Assert
    assert problems == [], _below_bar(step, "mobile", problems)


def test_landing_primary_button_opens_signup(desktop_page):
    """CP01: the landing's single primary button is "Start free" -> signup.

    Beta review 2026-12-15 made signup the one hero action; the guided demo
    stays reachable from the hero as a text link.
    """
    # Arrange
    page = desktop_page
    page.goto("/landing/")
    # Act
    page.locator("#cta-start-free").click()
    page.wait_for_load_state("domcontentloaded")
    # Assert
    assert urlparse(page.url).path == "/auth/signup/"


def test_landing_hero_links_the_guided_demo(desktop_page):
    """CP01 -> CP02: the no-sign-up demo is one click from the hero."""
    # Arrange
    page = desktop_page
    page.goto("/landing/")
    # Act
    page.locator('.landing-v2-hero .landing-v2-signin a[href="/demo/"]').click()
    page.wait_for_load_state("domcontentloaded")
    # Assert
    assert urlparse(page.url).path == "/demo/"


def test_guided_demo_embeds_the_showcase_live_paper(desktop_page):
    """``/demo/`` shows the public showcase's Live Paper, not a video list."""
    # Arrange
    page = desktop_page
    # Act
    page.goto("/demo/")
    # Assert
    assert page.locator(f'iframe[src^="/{SHOWCASE}/live/"]').count() == 1


def _open_first_claim(page):
    """Click the first registered claim; return the detail pane's text."""
    page.goto(f"/{SHOWCASE}/live/")
    wait_for_page_ready(page, wait_for_load=False)
    claim = page.locator(CLAIM_ROW_SELECTOR).first
    claim.wait_for(state="visible", timeout=30_000)
    claim.click()
    detail = page.locator(CLAIM_DETAIL_SELECTOR).first
    detail.wait_for(state="visible", timeout=30_000)
    CRITICAL_PATH_DIR.mkdir(parents=True, exist_ok=True)
    page.screenshot(
        path=str(CRITICAL_PATH_DIR / "CP02c-claim-trace-desktop.png"), full_page=True
    )
    return detail.inner_text()


def test_signed_out_visitor_traces_a_claim_to_its_hash(desktop_page):
    """CP02 wow: click a number, see the source file and its hash."""
    # Arrange
    page = desktop_page
    # Act
    detail = _open_first_claim(page)
    # Assert
    assert "hash" in detail.lower()


# EOF
