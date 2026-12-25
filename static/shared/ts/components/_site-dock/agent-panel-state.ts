/**
 * Agent panel — what is remembered and where the panel sits (pure helpers;
 * DOM wiring in chat-panel.ts).
 *
 * One place for the agent on every page (operator, 2026-12-06): a side panel
 * that narrows the page on a wide screen, a bottom sheet with two heights on a
 * narrow one. Open/collapsed beside the page, the side width and the sheet
 * height are kept per browser in localStorage, so they hold across pages and
 * visits. On a first visit nothing is kept yet: a signed-in user starts with the
 * side panel open (`opensOnFirstVisit`), everybody else with it collapsed.
 *
 * The sheet lies over the page, so it never opens by itself: on a narrow screen
 * every page starts with it closed (it hid a third of a ticket, 2026-12-23).
 */

export const PANEL_STATE_KEY = "stx-agent-panel";

/** At or above this viewport width the panel sits beside the page. */
export const SIDE_MIN_VIEWPORT = 1024;
export const DEFAULT_WIDTH = 380;
export const MIN_WIDTH = 320;
export const MAX_WIDTH = 720;
/** The page always keeps at least this much width next to the side panel. */
export const MIN_PAGE_WIDTH = 560;
export const KEY_RESIZE_STEP = 24;

export type PanelMode = "side" | "sheet";
/** Which edge of a wide screen the side panel sits on (operator, 2026-12-21: left). */
export type PanelSide = "left" | "right";
export const DEFAULT_SIDE: PanelSide = "left";
export type SheetHeight = "peek" | "tall";

export interface PanelState {
  /** Open beside the page. The sheet is open only on the page it was opened on. */
  open: boolean;
  width: number;
  sheet: SheetHeight;
}

export const DEFAULT_STATE: PanelState = {
  open: false,
  width: DEFAULT_WIDTH,
  sheet: "peek",
};

/** The saved state; anything unreadable falls back to the collapsed default. */
export function parseState(raw: string | null): PanelState {
  if (!raw) return { ...DEFAULT_STATE };
  try {
    const data = JSON.parse(raw) as Partial<PanelState> | null;
    if (!data || typeof data !== "object") return { ...DEFAULT_STATE };
    const width = Number(data.width);
    return {
      open: data.open === true,
      width: Number.isFinite(width) && width > 0 ? width : DEFAULT_WIDTH,
      sheet: data.sheet === "tall" ? "tall" : "peek",
    };
  } catch {
    return { ...DEFAULT_STATE };
  }
}

/**
 * Whether the panel opens by itself: nothing is saved in this browser (*raw* is
 * null) and the user is signed in (the panel's `data-first-open`). Operator,
 * 2026-12-18: open by default for signed-in users; closed once, it stays closed.
 */
export function opensOnFirstVisit(raw: string | null, signedIn: boolean): boolean {
  return raw === null && signedIn;
}

export function panelMode(viewportWidth: number): PanelMode {
  return viewportWidth >= SIDE_MIN_VIEWPORT ? "side" : "sheet";
}

/** The side width, kept between its limits and never squeezing the page out. */
export function clampWidth(width: number, viewportWidth: number): number {
  const ceiling = Math.max(
    MIN_WIDTH,
    Math.min(MAX_WIDTH, viewportWidth - MIN_PAGE_WIDTH),
  );
  return Math.round(Math.min(Math.max(width, MIN_WIDTH), ceiling));
}

/** The side named by the panel's `data-side`; anything else is the default. */
export function panelSide(value: string | null | undefined): PanelSide {
  if (value === "left" || value === "right") return value;
  return DEFAULT_SIDE;
}

/**
 * The side width a pointer at `clientX` asks for. The resize edge faces the
 * page, so dragging it toward the page widens the panel: rightward for a left
 * panel, leftward for a right one.
 */
export function widthFromPointer(
  side: PanelSide,
  clientX: number,
  viewportWidth: number,
): number {
  return side === "left" ? clientX : viewportWidth - clientX;
}

/** Width change for an arrow key on the resize edge; 0 for any other key. */
export function keyResizeDelta(side: PanelSide, key: string): number {
  const toward = side === "left" ? "ArrowRight" : "ArrowLeft";
  const away = side === "left" ? "ArrowLeft" : "ArrowRight";
  if (key === toward) return KEY_RESIZE_STEP;
  if (key === away) return -KEY_RESIZE_STEP;
  return 0;
}

const PEEK_RATIO = 0.3;
const PEEK_MIN = 216;
const PEEK_MAX = 300;
const TALL_RATIO = 0.86;

/** Sheet height in px: peek leaves the page usable, tall leaves its top bar. */
export function sheetHeight(sheet: SheetHeight, viewportHeight: number): number {
  if (sheet === "tall") return Math.round(viewportHeight * TALL_RATIO);
  const peek = Math.round(viewportHeight * PEEK_RATIO);
  return Math.min(Math.max(peek, PEEK_MIN), PEEK_MAX);
}

/** A vertical drag shorter than this leaves the sheet where it was. */
export const SHEET_DRAG_PX = 40;

/** Where a drag on the sheet's header ends: up grows, down shrinks then hides. */
export function sheetAfterDrag(
  sheet: SheetHeight,
  dy: number,
): SheetHeight | "collapsed" {
  if (dy <= -SHEET_DRAG_PX) return "tall";
  if (dy >= SHEET_DRAG_PX) return sheet === "tall" ? "peek" : "collapsed";
  return sheet;
}

const TITLE_SEPARATOR = /\s+[|·—–-]\s+/;
const SITE_NAME = /^scitex(\s+(cloud|hub))?$/i;
/** A trailing environment tag, as in "Writer (dev)". */
const ENVIRONMENT_TAG = /\s*\((dev|staging|local)\)\s*$/i;
export const MAX_PAGE_NAME = 32;

/**
 * The panel header: the project the assistant works in ("owner/first-study"
 * reads "first-study"), or nothing. The page's own name is not repeated —
 * that page is already open beside the panel.
 */
export function projectLabel(project: string | null | undefined): string {
  const name = (project ?? "").trim().split("/").filter(Boolean).pop() ?? "";
  return name.length > MAX_PAGE_NAME
    ? `${name.slice(0, MAX_PAGE_NAME - 1).trimEnd()}…`
    : name;
}

/**
 * The page's own name from its document title: its first two parts, without
 * the site name ("first-study · Live Paper · SciTeX" reads
 * "first-study · Live Paper").
 */
export function pageName(title: string, fallback: string): string {
  const parts = title
    .replace(ENVIRONMENT_TAG, "")
    .split(TITLE_SEPARATOR)
    .map((part) => part.trim())
    .filter((part) => part && !SITE_NAME.test(part));
  const name = parts.slice(0, 2).join(" · ") || fallback;
  return name.length > MAX_PAGE_NAME
    ? `${name.slice(0, MAX_PAGE_NAME - 1).trimEnd()}…`
    : name;
}
