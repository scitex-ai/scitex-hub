/**
 * VerticalResizer: pulling the divider between the file tree and "Recent".
 *
 * Real pointer events on real elements. jsdom has no layout, so each panel
 * answers the height its styles and the "collapsed" class would give it.
 */

import { beforeEach, describe, expect, it } from "vitest";
import { VerticalResizer } from "@/components/resizer/_vertical";

const CLOSED = 24;
const HEIGHT = 600;
let bar: HTMLElement;
let recent: HTMLElement;

function layout(el: HTMLElement, open: () => number): void {
  Object.defineProperty(el, "offsetHeight", { get: open, configurable: true });
}

function pull(from: number, to: number): void {
  const at = (type: string, y: number, target: EventTarget) =>
    target.dispatchEvent(new MouseEvent(type, { clientY: y, bubbles: true, cancelable: true }));
  at("pointerdown", from, bar);
  // A hand moves in small steps; the first ones stay below the threshold.
  const step = Math.sign(to - from) * 5;
  for (let y = from + step; Math.abs(y - to) > 5; y += step) at("pointermove", y, document);
  at("pointermove", to, document);
  at("pointerup", to, document);
}

beforeEach(() => {
  localStorage.clear();
  document.body.innerHTML = `
    <div id="split"><div class="tree"></div><div id="bar"></div><div class="recent"></div></div>`;
  bar = document.getElementById("bar") as HTMLElement;
  bar.setPointerCapture = () => undefined;
  recent = document.querySelector(".recent") as HTMLElement;
  const tree = document.querySelector(".tree") as HTMLElement;
  const open = () =>
    recent.classList.contains("collapsed") ? CLOSED : parseFloat(recent.style.flexBasis) || 180;
  layout(recent, open);
  layout(tree, () => HEIGHT - open());
  layout(document.getElementById("split") as HTMLElement, () => HEIGHT);
  new VerticalResizer(bar, {
    top: ".tree",
    bottom: ".recent",
    icon: "",
    title: "",
    isMostTop: false,
    isMostBottom: true,
    thresholdPx: 48,
    isInApp: true,
    storageKey: "test-split",
  });
});

describe("the divider above Recent", () => {
  it("closes it to its title line when pulled all the way down", () => {
    pull(420, 640);
    expect(recent.classList.contains("collapsed")).toBe(true);
  });

  it("opens it again when pulled up", () => {
    pull(420, 640);
    pull(576, 400);
    expect(recent.offsetHeight).toBeGreaterThan(150);
  });

  it("opens it again within the same pull", () => {
    const at = (type: string, y: number, target: EventTarget) =>
      target.dispatchEvent(new MouseEvent(type, { clientY: y, bubbles: true, cancelable: true }));
    at("pointerdown", 420, bar);
    for (const y of [500, 580, 640, 560, 480, 420]) at("pointermove", y, document);
    at("pointerup", 420, document);
    expect(recent.classList.contains("collapsed")).toBe(false);
  });
});
