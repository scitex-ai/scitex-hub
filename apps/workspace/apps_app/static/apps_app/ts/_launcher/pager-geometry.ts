/**
 * Launcher pager geometry: the PURE maths behind the pages (how many rows
 * fit, which page a scroll offset shows, the dock frame, whether arrows
 * may show). launcher/pager.ts measures the DOM and hands the numbers in;
 * it re-exports everything here, so callers keep importing from ./pager.
 */

export interface PageLayoutInput {
  /** Pixels available for tile rows (grid top to viewport bottom, minus dots). */
  available: number;
  tileHeight: number;
  rowGap: number;
  cols: number;
  tileCount: number;
}

export interface PageLayout {
  rows: number;
  perPage: number;
  pageCount: number;
}

/**
 * How many rows fit, how many tiles that makes per page, and how many pages.
 * Pure: the class below measures the DOM and hands the numbers in.
 */
export function computePageLayout(input: PageLayoutInput): PageLayout {
  const tileHeight = input.tileHeight > 0 ? input.tileHeight : 120;
  const rowGap = Math.max(0, input.rowGap);
  const cols = Math.max(1, Math.floor(input.cols) || 1);
  const rows = Math.max(
    1,
    Math.floor((Math.max(0, input.available) + rowGap) / (tileHeight + rowGap)),
  );
  const perPage = rows * cols;
  const pageCount = Math.max(
    1,
    Math.ceil(Math.max(0, input.tileCount) / perPage),
  );
  return { rows, perPage, pageCount };
}

/**
 * The grid is 4 columns at EVERY width (operator 2026-09-14: the launcher
 * order is designed in rows of 4, one group per row; 6 columns interleaved
 * the groups). launcher/grid.css declares it as --launcher-cols; 4 is also
 * the fallback where the property cannot be read (jsdom, pre-layout).
 */
export const LAUNCHER_COLUMNS = 4;

export function readColumns(
  grid: HTMLElement,
  _viewportWidth?: number,
): number {
  const declared = parseInt(
    getComputedStyle(grid).getPropertyValue("--launcher-cols"),
    10,
  );
  if (Number.isFinite(declared) && declared > 0) return declared;
  return LAUNCHER_COLUMNS;
}

/**
 * Which page a horizontal scroll offset shows: the nearest snap point,
 * clamped to the pages that exist. Drives the active dot and the arrows, so
 * a rubber-band overscroll past either end (iOS) never lights a dot that is
 * not there.
 */
export function pageIndexFor(
  scrollLeft: number,
  pageWidth: number,
  pageCount: number,
): number {
  const last = Math.max(0, Math.floor(pageCount) - 1);
  if (!(pageWidth > 0)) return 0;
  const index = Math.round(scrollLeft / pageWidth);
  return Math.min(Math.max(0, index), last);
}

/**
 * Whether the scroller rests on a page boundary (within a pixel, for
 * sub-pixel layout). An offset between two pages shows the current page slid
 * sideways and a clipped strip of the next one. An unmeasured page counts as
 * aligned: there is nothing to correct yet.
 */
export function isOnPageBoundary(scrollLeft: number, pageWidth: number): boolean {
  if (!(pageWidth > 0)) return true;
  const offset = scrollLeft - Math.round(scrollLeft / pageWidth) * pageWidth;
  return Math.abs(offset) <= 1;
}

/** Smallest gap kept between the dock and either viewport edge. */
export const DOCK_MIN_GUTTER = 8;

export interface DockFrame {
  /** Dock width in px. */
  width: number;
  /** Viewport x of the dock's centre in px (the dock is translateX(-50%)). */
  center: number;
}

/**
 * The dock's frame on Home: the SAME left/right edges as the group panels
 * (operator, 2026-09-14, after the real iOS home screen, whose dock lines up
 * with the icon grid). Clamped so it never leaves the viewport.
 */
export function dockFrameFor(
  left: number,
  right: number,
  viewportWidth: number,
): DockFrame {
  const minLeft = DOCK_MIN_GUTTER;
  const maxRight = Math.max(minLeft, viewportWidth - DOCK_MIN_GUTTER);
  const l = Math.min(Math.max(left, minLeft), maxRight);
  const r = Math.max(Math.min(right, maxRight), l);
  return { width: r - l, center: (l + r) / 2 };
}

/** Below this width the arrows never show (matches launcher/mobile.css). */
export const ARROWS_MIN_WIDTH = 768;

/** Whether page arrows may be shown: wide viewport AND a fine, hovering pointer. */
export function arrowsAllowed(): boolean {
  if (window.innerWidth < ARROWS_MIN_WIDTH) return false;
  try {
    return window.matchMedia("(hover: hover) and (pointer: fine)").matches;
  } catch {
    return false;
  }
}
