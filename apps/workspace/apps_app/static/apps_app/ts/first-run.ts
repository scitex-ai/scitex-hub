/**
 * Getting-started acknowledgement.
 *
 * The checklist carries the "First ... done" lines for steps completed since
 * the user last looked (data-achievements, one line each). Each is shown once,
 * with the site's existing toast, so it never blocks anything.
 */

import { showToast } from "@utils/ui";

const GAP_MS = 4500; // one at a time: each fades (4 s) before the next

export function showAchievements(panel: HTMLElement | null): void {
  if (!panel) return;
  const lines = (panel.dataset.achievements || "").split("\n").filter(Boolean);
  lines.forEach((line, index) => {
    window.setTimeout(() => showToast(line, "success", 4000, { belowHeader: true }), index * GAP_MS);
  });
}

function init(): void {
  showAchievements(document.getElementById("first-run-checklist"));
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
