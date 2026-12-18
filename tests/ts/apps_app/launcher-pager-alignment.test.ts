/**
 * Home pages stay on a page boundary (beta review 2026-12-15, Home at 1280).
 *
 * A viewport change the pager does not rebuild for (same page plan) left the
 * scroller at an offset between two pages: the current page slid left and a
 * clipped strip of the next page's bands showed at the right edge. The pager
 * now puts the reader back on the page they were on whenever the scroller
 * rests off a boundary.
 *
 * isOnPageBoundary: the pure test of "resting on a page".
 * LauncherPager: a relayout with an unchanged plan restores the settled page.
 */

import { describe, expect, it } from "vitest";

import { isOnPageBoundary, LauncherPager } from "@apps_app/_launcher/pager";

describe("isOnPageBoundary", () => {
  it("accepts an exact page multiple", () => {
    // Arrange
    const [scrollLeft, pageWidth] = [632, 632];
    // Act
    const aligned = isOnPageBoundary(scrollLeft, pageWidth);
    // Assert
    expect(aligned).toBe(true);
  });

  it("accepts sub-pixel rounding next to a boundary", () => {
    // Arrange
    const [scrollLeft, pageWidth] = [631.5, 632];
    // Act
    const aligned = isOnPageBoundary(scrollLeft, pageWidth);
    // Assert
    expect(aligned).toBe(true);
  });

  it("rejects an offset between two pages", () => {
    // Arrange
    const [scrollLeft, pageWidth] = [69, 632];
    // Act
    const aligned = isOnPageBoundary(scrollLeft, pageWidth);
    // Assert
    expect(aligned).toBe(false);
  });

  it("treats an unmeasured page as aligned", () => {
    // Arrange
    const [scrollLeft, pageWidth] = [69, 0];
    // Act
    const aligned = isOnPageBoundary(scrollLeft, pageWidth);
    // Assert
    expect(aligned).toBe(true);
  });
});

function pagedGrid(pageWidth: number): {
  grid: HTMLElement;
  dots: HTMLElement;
  scrolls: number[];
} {
  document.body.innerHTML = `
    <div id="host">
      <div class="launcher-grid" id="launcher-grid">
        <div class="launcher-page" data-launcher-fixed-page="favorites"></div>
        <div class="launcher-group" data-group="work" aria-label="Work">
          <a class="launcher-tile" data-module="a"></a>
          <a class="launcher-tile" data-module="b"></a>
        </div>
      </div>
    </div>
    <div id="dots"></div>`;
  const grid = document.getElementById("launcher-grid") as HTMLElement;
  const dots = document.getElementById("dots") as HTMLElement;
  Object.defineProperty(grid, "clientWidth", { value: pageWidth });
  const scrolls: number[] = [];
  let left = 0;
  Object.defineProperty(grid, "scrollLeft", {
    get: () => left,
    set: (value: number) => {
      left = value;
    },
  });
  grid.scrollTo = ((options: ScrollToOptions) => {
    left = Number(options.left ?? 0);
    scrolls.push(left);
  }) as typeof grid.scrollTo;
  return { grid, dots, scrolls };
}

describe("LauncherPager relayout", () => {
  it("puts the reader back on the settled page after an off-boundary rest", () => {
    // Arrange
    const { grid, dots } = pagedGrid(632);
    const pager = new LauncherPager(grid, dots);
    pager.init();
    pager.goTo(1);
    grid.dispatchEvent(new Event("scroll"));
    grid.scrollLeft = 69;
    // Act
    window.dispatchEvent(new Event("resize"));
    // Assert
    expect(grid.scrollLeft).toBe(632);
  });

  it("leaves an aligned scroller alone", () => {
    // Arrange
    const { grid, dots, scrolls } = pagedGrid(632);
    const pager = new LauncherPager(grid, dots);
    pager.init();
    pager.goTo(1);
    grid.dispatchEvent(new Event("scroll"));
    const before = scrolls.length;
    // Act
    window.dispatchEvent(new Event("resize"));
    // Assert
    expect(scrolls.length).toBe(before);
  });
});
