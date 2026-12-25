/**
 * The open dock is a transient menu (first-researcher journey 2026-12-06,
 * card hub-journey-dock-stays-open-covers-actions-20261206): it stayed open
 * across pages and covered primary actions such as FigRecipe's "Plot" on a
 * phone.
 *
 * 1. A press anywhere on the page (outside the dock, its chat panel and the
 *    chat's launcher) collapses the open dock. The press itself is never
 *    swallowed: it still reaches the control under it. The launcher stands
 *    above the open dock and moves down with it, away from under the finger.
 * 2. Following an app link in the dock saves the collapsed state, so the next
 *    page opens with the pill, never with the dock over its content.
 */
import { isMinimized, MINIMIZED_KEY } from "./minimize";

export function isOwnedByDock(dock: HTMLElement, target: EventTarget | null): boolean {
  return (
    target instanceof Element &&
    (dock.contains(target) ||
      !!target.closest(
        "[data-dock-chat-panel], [data-dock-chat-launcher], [data-dock-menu]",
      ))
  );
}

/** Install the listeners; `collapse` minimizes the dock and saves that. */
export function initOutsidePressCollapse(
  dock: HTMLElement,
  collapse: () => void,
): void {
  document.addEventListener(
    "pointerdown",
    (event) => {
      if (!dock.isConnected || isMinimized(dock)) return;
      if (dock.classList.contains("site-dock--dragging")) return;
      if (isOwnedByDock(dock, event.target)) return;
      collapse();
    },
    { capture: true, passive: true },
  );
  dock.addEventListener("click", (event) => {
    const link = event.target instanceof Element
      ? event.target.closest<HTMLAnchorElement>("a[href]")
      : null;
    if (!link || link.hasAttribute("data-dock-chat-toggle")) return;
    try {
      window.localStorage.setItem(MINIMIZED_KEY, "1");
    } catch {
      /* storage unavailable: the next page renders the pill anyway */
    }
  });
}
