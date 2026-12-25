/**
 * The tab and button labels of the page beside the agent panel.
 *
 * The assistant may name only controls that really exist (rehearsal 3,
 * 2026-12-17: a model named five tabs the page does not have). The panel is a
 * same-origin iframe, so it reads the page's own visible tabs and buttons at
 * send time and passes their labels as ``context.page_controls``; the server
 * lists them in the system text as the only controls the model may name.
 */

export const MAX_CONTROLS = 20;
export const MAX_LABEL = 40;

const SELECTOR = [
  '[role="tab"]',
  "[aria-selected]",
  ".stx-content-tabs__tab",
  '[role="tablist"] button',
  ".nav-tabs a",
  ".nav-tabs button",
  "[data-tab]",
  "main button",
].join(", ");

function visible(element: Element): boolean {
  const html = element as HTMLElement;
  if (html.hidden || html.getAttribute("aria-hidden") === "true") return false;
  if (html.closest("[hidden], [aria-hidden='true']")) return false;
  return true;
}

/** Visible, distinct labels of ``doc``'s tabs and main buttons (at most 20). */
export function pageControls(doc: Document): string[] {
  const labels: string[] = [];
  for (const element of Array.from(doc.querySelectorAll(SELECTOR))) {
    if (!visible(element)) continue;
    const text = (element.textContent || element.getAttribute("aria-label") || "")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, MAX_LABEL);
    if (text && !labels.includes(text)) labels.push(text);
    if (labels.length >= MAX_CONTROLS) break;
  }
  return labels;
}

/** The page under the panel (the same-origin parent), or none. */
export function parentPageControls(win: Window = window): string[] {
  try {
    if (win.parent === win) return [];
    return pageControls(win.parent.document);
  } catch {
    return []; // a cross-origin parent: nothing to read
  }
}
