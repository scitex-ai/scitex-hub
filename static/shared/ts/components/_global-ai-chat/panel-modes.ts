/**
 * AI panel modes: create the console terminal and the jobs list, and open the
 * console only once the panel is actually shown.
 *
 * Connecting a console terminal starts (or resumes) the user's computing
 * environment, which is billed. Connecting it on every page load, with the
 * panel collapsed, restarted an environment the user had just stopped (or
 * the idle stop had paused) as soon as any hub page was opened.
 */

import { AIPanelConsoleMode } from "./console-mode";
import { AIPanelJobsMode } from "./jobs-mode";

export { whenPanelShown } from "./panel-visibility";

/** Start ``existing`` (or a new console) in the panel; ``null`` without one. */
export function startConsoleMode(
  existing: AIPanelConsoleMode | null,
): AIPanelConsoleMode | null {
  const containerEl = document.getElementById("stx-shell-ai-console-terminal");
  if (!containerEl) return existing;
  const consoleMode = existing ?? new AIPanelConsoleMode();
  const button = (id: string) =>
    document.getElementById(id) as HTMLButtonElement | null;
  const toolbar = {
    cameraBtn: button("stx-shell-ai-console-camera"),
    sketchBtn: button("stx-shell-ai-console-sketch"),
    micBtn: button("stx-shell-ai-console-mic"),
    fileInput: document.getElementById(
      "stx-shell-ai-console-image-file",
    ) as HTMLInputElement | null,
  };
  void consoleMode.init(
    containerEl,
    document.getElementById("stx-shell-ai-console-status"),
    toolbar,
    document.getElementById("stx-shell-ai-console-tabs-list"),
  );
  return consoleMode;
}

/** Start ``existing`` (or a new jobs list) in the panel; ``null`` without one. */
export function startJobsMode(
  existing: AIPanelJobsMode | null,
): AIPanelJobsMode | null {
  const listEl = document.getElementById("stx-shell-ai-jobs-list");
  const summaryEl = document.getElementById("stx-shell-ai-jobs-summary");
  if (!listEl || !summaryEl) return existing;
  const jobsMode = existing ?? new AIPanelJobsMode();
  jobsMode.init(listEl, summaryEl);
  return jobsMode;
}
