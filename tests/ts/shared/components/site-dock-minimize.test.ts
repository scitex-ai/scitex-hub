/**
 * Site dock minimize — state, persistence, and the live height variable.
 */

import { beforeEach, describe, expect, it } from "vitest";

import {
  gripTap,
  isDrag,
  LIVE_HEIGHT_VAR,
  MINIMIZED_CLASS,
  MINIMIZED_KEY,
  readMinimized,
  setMinimized,
  TAP_SLOP_PX,
} from "@/components/_site-dock/minimize";

function makeDock(height: number): HTMLElement {
  const dock = document.createElement("nav");
  dock.innerHTML =
    '<button data-dock-grabber data-label-move="Move dock" data-label-show="Show dock"></button>';
  dock.getBoundingClientRect = () => ({ height }) as DOMRect;
  document.body.appendChild(dock);
  return dock;
}

describe("site dock minimize", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
    document.documentElement.style.removeProperty(LIVE_HEIGHT_VAR);
    window.localStorage.clear();
  });

  it("minimize adds the pill class", () => {
    const dock = makeDock(44);
    setMinimized(dock, true);
    expect(dock.classList.contains(MINIMIZED_CLASS)).toBe(true);
  });

  it("minimize is remembered per device", () => {
    setMinimized(makeDock(44), true);
    expect(readMinimized()).toBe(true);
  });

  it("is minimized by default, before any choice is saved", () => {
    expect(readMinimized()).toBe(true);
  });

  it("restoring the dock is remembered as the open dock", () => {
    const dock = makeDock(150);
    setMinimized(dock, true);
    setMinimized(dock, false);
    expect([readMinimized(), window.localStorage.getItem(MINIMIZED_KEY)]).toEqual([false, "0"]);
  });

  it("an unsaved state change leaves the default alone", () => {
    setMinimized(makeDock(150), false, false);
    expect(readMinimized()).toBe(true);
  });

  it("publishes the dock's real height for scroll alignment", () => {
    setMinimized(makeDock(44), true);
    expect(
      document.documentElement.style.getPropertyValue(LIVE_HEIGHT_VAR),
    ).toBe("44px");
  });

  it("labels the pill as Show dock", () => {
    const dock = makeDock(44);
    setMinimized(dock, true);
    expect(
      dock.querySelector("[data-dock-grabber]")?.getAttribute("aria-label"),
    ).toBe("Show dock");
  });

  it("one tap on the grip minimizes the dock", () => {
    expect(gripTap(false)).toBe("minimize");
  });

  it("one tap on the pill restores the dock", () => {
    expect(gripTap(true)).toBe("restore");
  });

  it("travel under the slop is a tap", () => {
    expect(isDrag(TAP_SLOP_PX - 1, 0)).toBe(false);
  });

  it("travel at the slop is a drag", () => {
    expect(isDrag(0, TAP_SLOP_PX)).toBe(true);
  });
});
