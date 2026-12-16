/**
 * Wait for the AI panel to be shown (its ``collapsed`` class removed, by any
 * toggle). Kept free of other imports so it can be tested on its own.
 */

const waiting = new WeakMap<HTMLElement, MutationObserver>();

/**
 * Run ``show`` now if ``panel`` is shown (or absent), otherwise once it is
 * first shown (its ``collapsed`` class removed, by any toggle).
 */
export function whenPanelShown(panel: HTMLElement | null, show: () => void): void {
  if (!panel || !panel.classList.contains("collapsed")) {
    show();
    return;
  }
  if (waiting.has(panel)) return;
  const observer = new MutationObserver(() => {
    if (panel.classList.contains("collapsed")) return;
    observer.disconnect();
    waiting.delete(panel);
    show();
  });
  waiting.set(panel, observer);
  observer.observe(panel, { attributes: true, attributeFilter: ["class"] });
}
