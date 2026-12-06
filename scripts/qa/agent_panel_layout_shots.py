#!/usr/bin/env python3
"""Agent panel layout probe: page height chain and panel body, closed vs open.

Operator 2026-12-06 (Writer page, 1280 px): with the agent panel open on the
right, the page's workspace filled only the top ~460 px and the panel body
was empty. This probe measures what he saw, for any page, at the desktop and
phone sizes we support, with the panel closed and open:

  * the height of every ancestor of the element at the centre of the page
    (the "height chain"), plus html/body/main, against the viewport height;
  * the panel's mode (side/sheet), its frame's src and size, and whether the
    embedded conversation shows its message box.

It writes one PNG per capture to --out and prints one JSON line per capture.

    python scripts/qa/agent_panel_layout_shots.py \
        --base https://compute-03-net.scitex.ai \
        --storage-state state.json --out shots/ --tag before \
        --page writer=/apps/writer/?project=<owner>/<slug> --page scholar=/apps/scholar/

Sign-in comes from a Playwright storage state of a throwaway user created
through the site (--storage-state). No user is created or changed here.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

SIZES = [
    ("1280", 1280, 780, False),
    ("1440", 1440, 900, False),
    ("1920", 1920, 1080, False),
    ("390", 390, 844, True),
]
PANEL_STATE_KEY = "stx-agent-panel"

CHAIN_JS = """() => {
  const vh = innerHeight;
  const header = document.querySelector('.global-header');
  const hb = header ? header.getBoundingClientRect().bottom : 0;
  const main = document.querySelector('#main-content');
  const mr = main ? main.getBoundingClientRect() : {left: 0, width: innerWidth};
  const x = Math.round(mr.left + Math.min(mr.width, innerWidth) / 2);
  const y = Math.round(hb + 120);
  const desc = (el) => {
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    const cls = String(el.className && el.className.baseVal !== undefined ? el.className.baseVal : el.className).trim().split(/\\s+/).slice(0, 3).join('.');
    return {el: el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (cls ? '.' + cls : ''),
            top: Math.round(r.top), h: Math.round(r.height), w: Math.round(r.width),
            css: [cs.display, cs.position, 'h=' + cs.height, 'minh=' + cs.minHeight, 'flex=' + cs.flex].join(' ')};
  };
  let el = document.elementFromPoint(x, y);
  const chain = [];
  while (el && el !== document.documentElement) { chain.push(desc(el)); el = el.parentElement; }
  chain.push(desc(document.documentElement));
  const panel = document.querySelector('[data-dock-chat-panel]');
  const frame = panel && panel.querySelector('[data-dock-chat-frame]');
  let frameInfo = null;
  if (frame) {
    const fr = frame.getBoundingClientRect();
    let doc = null; try { doc = frame.contentDocument; } catch (e) {}
    const box = doc && [...doc.querySelectorAll('textarea, [contenteditable="true"], input[type="text"]')]
      .find(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; });
    frameInfo = {src: frame.getAttribute('src'), w: Math.round(fr.width), h: Math.round(fr.height),
                 docUrl: doc ? doc.location.href : null,
                 bodyText: doc && doc.body ? doc.body.innerText.trim().slice(0, 80) : null,
                 inputVisible: Boolean(box), inputTag: box ? box.tagName.toLowerCase() + (box.id ? '#' + box.id : '') : null};
  }
  return {vh, vw: innerWidth, probe: [x, y], htmlClass: document.documentElement.className,
          panelHidden: panel ? panel.hidden : null, panelMode: panel ? panel.dataset.mode : null,
          frame: frameInfo, chain};
}"""


def capture(context, base, name, path, size, out, tag):
    label, w, h, phone = size
    page = context.new_page()
    page.set_viewport_size({"width": w, "height": h})
    page.goto(base + path, wait_until="load", timeout=90000)
    page.wait_for_timeout(5000)
    results = []
    for state in ("closed", "open"):
        if state == "open":
            launcher = page.locator("[data-dock-chat-launcher]")
            if launcher.is_visible():
                launcher.click()
            else:
                page.locator("[data-dock-chat-toggle]").first.click()
            page.wait_for_timeout(7000)
        data = page.evaluate(CHAIN_JS)
        shot = out / f"{tag}-{name}-{label}-{state}.png"
        page.screenshot(path=str(shot))
        data.update(page=name, size=label, state=state, shot=str(shot))
        print(json.dumps(data), flush=True)
        results.append(data)
    # Leave the panel closed for the next capture.
    page.evaluate(f"localStorage.removeItem('{PANEL_STATE_KEY}')")
    page.close()
    results.append(capture_preopened(context, base, name, path, size, out, tag))
    return results


def capture_preopened(context, base, name, path, size, out, tag):
    """The panel remembered open from an earlier page: it opens during load."""
    label, w, h, _phone = size
    page = context.new_page()
    page.set_viewport_size({"width": w, "height": h})
    page.add_init_script(
        f"try {{ localStorage.setItem('{PANEL_STATE_KEY}', "
        "JSON.stringify({open: true, width: 380, sheet: 'peek'})); } catch (e) {}"
    )
    page.goto(base + path, wait_until="load", timeout=90000)
    samples = []
    for wait_ms in (1000, 3000, 8000):
        page.wait_for_timeout(wait_ms)
        samples.append(page.evaluate(CHAIN_JS))
    toggle_log = page.locator("#btn-toggle-log")
    if toggle_log.count() and toggle_log.is_visible():
        toggle_log.click()
        page.wait_for_timeout(2000)
        samples.append(page.evaluate(CHAIN_JS))
    shot = out / f"{tag}-{name}-{label}-preopen.png"
    page.screenshot(path=str(shot))
    data = samples[-1]
    data.update(
        page=name,
        size=label,
        state="preopen",
        shot=str(shot),
        timeline=[
            {
                "chain_h": [c["h"] for c in s["chain"][-6:]],
                "input": (s["frame"] or {}).get("inputVisible"),
            }
            for s in samples
        ],
    )
    print(json.dumps(data), flush=True)
    page.evaluate(f"localStorage.removeItem('{PANEL_STATE_KEY}')")
    page.close()
    return data


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", required=True)
    ap.add_argument("--storage-state", required=True)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--tag", default="probe")
    ap.add_argument("--page", action="append", required=True, help="name=/path/")
    ap.add_argument("--sizes", default="1280,1440,1920,390")
    ap.add_argument("--chrome", default=os.environ.get("PLAYWRIGHT_CHROME"))
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    wanted = args.sizes.split(",")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome or None)
        for spec in args.page:
            name, path = spec.split("=", 1)
            for size in [s for s in SIZES if s[0] in wanted]:
                phone = size[3]
                context = browser.new_context(
                    storage_state=args.storage_state,
                    viewport={"width": size[1], "height": size[2]},
                    is_mobile=phone,
                    has_touch=phone,
                    device_scale_factor=3 if phone else 1,
                    color_scheme="dark",
                )
                capture(context, args.base, name, path, size, args.out, args.tag)
                context.close()
        browser.close()


if __name__ == "__main__":
    main()
