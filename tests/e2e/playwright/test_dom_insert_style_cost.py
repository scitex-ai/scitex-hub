"""Inserting thousands of nodes stays cheap with the dock and agent panel open.

Live Paper perf audit, 2026-12-06: `:has()` rules anchored on <html>/<body>
(site-dock.css, 14-responsive.css, ...) made every DOM change re-check the
style of the whole document. PDF.js builds a text layer by appending one span
per word and measuring it, so 16 pages took 392 s instead of 1 s, scrolling
ran at 0.6 fps and the agent panel answered after 14-33 s.

This replays that pattern on a real Hub page with the built assets: 5,000
absolutely positioned spans appended into the main content, each one's
computed style read right after insertion (a forced style recalc per span,
the cost an ancestor :has() multiplies by the page size), with the dock
expanded at the bottom (the state the old rules keyed on) and the agent
panel open and closed. Before the fix this took tens of seconds; after it, a
few hundred milliseconds. The bound is generous for slow CI runners.
"""

import json

import pytest

from tests.e2e.playwright.page_ready import wait_for_page_ready

SPANS = 5_000
#: Generous: measured ~0.2-0.6 s after the fix, tens of seconds before it.
BOUND_MS = 2_000

EXPANDED_DOCK_AND_PANEL = """(open) => {
  try {
    localStorage.setItem('stx-site-dock-minimized', '0');
    localStorage.removeItem('stx-site-dock-position');
    localStorage.setItem('stx-agent-panel',
      JSON.stringify({open: open, width: 380, sheet: 'peek'}));
  } catch (e) {}
}"""

INSERT_AND_MEASURE = """(n) => {
  const host = document.querySelector('#main-content, main, [role="main"]')
    || document.body;
  const layer = document.createElement('div');
  layer.className = 'textLayer';
  layer.style.cssText = 'position:relative;height:600px;overflow:hidden';
  host.appendChild(layer);
  const t0 = performance.now();
  for (let i = 0; i < n; i++) {
    const s = document.createElement('span');
    s.textContent = 'word' + i;
    s.style.cssText = 'position:absolute;white-space:pre;left:'
      + (i % 60) * 14 + 'px;top:' + Math.floor(i / 60) * 7 + 'px';
    layer.appendChild(s);
    getComputedStyle(s).color;  // forces a style recalc per span
  }
  const ms = performance.now() - t0;
  layer.remove();
  return ms;
}"""


@pytest.mark.parametrize(
    "panel_open", [False, True], ids=["panel-closed", "panel-open"]
)
@pytest.mark.parametrize(
    "fixture", ["authenticated_desktop_page", "authenticated_mobile_page"]
)
def test_inserting_text_layer_spans_does_not_recalc_the_whole_page(
    request, fixture, panel_open
):
    # Arrange
    page = request.getfixturevalue(fixture)
    page.add_init_script(f"({EXPANDED_DOCK_AND_PANEL})({json.dumps(panel_open)})")
    page.goto("/", wait_until="load")
    wait_for_page_ready(page)
    page.wait_for_function(
        "() => document.documentElement.classList.contains('stx-site-dock')"
    )
    docked = page.evaluate(
        "() => document.documentElement.classList.contains('stx-site-dock-docked')"
    )
    # Act
    elapsed_ms = page.evaluate(INSERT_AND_MEASURE, SPANS)
    # Assert -- the dock really is expanded at the bottom (the state the old
    # :has() rules keyed on), and 5,000 style-checked insertions stay fast.
    assert (docked, elapsed_ms < BOUND_MS) == (True, True), (
        f"docked={docked}, {SPANS} spans took {elapsed_ms:.0f} ms "
        f"(bound {BOUND_MS} ms) on {fixture}, panel_open={panel_open}"
    )
