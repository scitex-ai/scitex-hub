/**
 * The dock publishes its state on <html> so page-wide CSS never needs an
 * ancestor :has() (Live Paper perf audit 2026-12-06: 392 s -> seconds).
 */

import { afterEach, describe, expect, it } from "vitest";

import {
  ROOT_DOCKED_CLASS,
  ROOT_PRESENT_CLASS,
  mirrorDockStateToRoot,
} from "@/components/_site-dock/root-state";

const flush = () => new Promise<void>((resolve) => setTimeout(resolve, 0));

function dockWith(classes: string): HTMLElement {
  document.body.innerHTML = `<nav class="${classes}" data-site-dock></nav>`;
  return document.querySelector<HTMLElement>("[data-site-dock]")!;
}

describe("site dock root state", () => {
  afterEach(() => {
    document.documentElement.className = "";
  });

  it("marks <html> as carrying a dock", () => {
    // Arrange
    const dock = dockWith("site-dock site-dock--minimized");
    // Act
    mirrorDockStateToRoot(dock);
    // Assert
    expect(document.documentElement.classList.contains(ROOT_PRESENT_CLASS)).toBe(true);
  });

  it("is docked only when expanded at the bottom edge", () => {
    // Arrange
    const states = [
      "site-dock",
      "site-dock site-dock--minimized",
      "site-dock site-dock--floating",
    ];
    // Act
    const docked = states.map((classes) => {
      mirrorDockStateToRoot(dockWith(classes));
      return document.documentElement.classList.contains(ROOT_DOCKED_CLASS);
    });
    // Assert
    expect(docked).toEqual([true, false, false]);
  });

  it("follows later class changes on the dock", async () => {
    // Arrange
    const dock = dockWith("site-dock site-dock--minimized");
    mirrorDockStateToRoot(dock);
    const seen: boolean[] = [];
    // Act
    dock.classList.remove("site-dock--minimized");
    await flush();
    seen.push(document.documentElement.classList.contains(ROOT_DOCKED_CLASS));
    dock.classList.add("site-dock--floating");
    await flush();
    seen.push(document.documentElement.classList.contains(ROOT_DOCKED_CLASS));
    // Assert
    expect(seen).toEqual([true, false]);
  });
});
