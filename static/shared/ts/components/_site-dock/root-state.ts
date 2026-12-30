/**
 * Dock state on <html> — the hook page-wide CSS reads instead of `:has()`.
 *
 * Page-wide rules used to ask `html:has(> body > .site-dock:not(...))` /
 * `body:has(.site-dock ...)`. A `:has()` anchored on <html>/<body> makes the
 * browser re-check the whole document on every DOM change: a PDF.js text
 * layer inserts thousands of spans and the Live Paper page needed 392 s to
 * build 16 pages (1 s without those rules) and scrolled at 0.6 fps (perf
 * audit 2026-12-06). The dock is the only thing that changes this state, so
 * the dock publishes it:
 *
 * - `html.stx-site-dock`        a site dock is on the page;
 * - `html.stx-site-dock-docked` it is expanded at the bottom edge (neither
 *                               floating nor minimized to the pill).
 *
 * A MutationObserver on the dock's own class attribute keeps both in sync
 * with every code path that changes the dock (drag, minimize, scroll
 * collapse, resize) without each one having to remember to call this. It
 * observes one element's attribute, never the page.
 */

import { MINIMIZED_CLASS } from "./minimize";

export const ROOT_PRESENT_CLASS = "stx-site-dock";
export const ROOT_DOCKED_CLASS = "stx-site-dock-docked";
export const FLOATING_CLASS = "site-dock--floating";

/** Expanded at the bottom edge: the state that needs scroll clearance. */
export function isDockedOpen(dock: HTMLElement): boolean {
  return (
    !dock.classList.contains(FLOATING_CLASS) &&
    !dock.classList.contains(MINIMIZED_CLASS)
  );
}

export function syncRootState(
  dock: HTMLElement,
  root: HTMLElement = document.documentElement,
): void {
  root.classList.add(ROOT_PRESENT_CLASS);
  root.classList.toggle(ROOT_DOCKED_CLASS, isDockedOpen(dock));
}

/** Publish the dock's state on <html> now and whenever its classes change. */
export function mirrorDockStateToRoot(
  dock: HTMLElement,
  root: HTMLElement = document.documentElement,
): MutationObserver | null {
  syncRootState(dock, root);
  if (typeof MutationObserver === "undefined") return null;
  const observer = new MutationObserver(() => syncRootState(dock, root));
  observer.observe(dock, { attributes: true, attributeFilter: ["class"] });
  return observer;
}
