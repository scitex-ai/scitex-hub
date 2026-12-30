/**
 * `scitex:assistant-step-done`: the assistant pane finished an app operation.
 *
 * Dispatched on `window` when a pane step that ran an app's scitex.apis
 * operation ends with status ok, so the app page can refresh what the step
 * changed (SERI's 記事 tab after `seri.articles.build`). The pane usually
 * lives in an iframe beside the page (agent panel), so the event is also
 * dispatched on the parent window when it is same-origin.
 *
 *   window.addEventListener("scitex:assistant-step-done", (e) => {
 *     const { package: pkg, operation, project } = e.detail;
 *     if (pkg === "seri" && project === currentProject) reloadArticles();
 *   });
 */

export const STEP_DONE_EVENT = "scitex:assistant-step-done";

export interface StepDoneDetail {
  /** The scitex.apis package, e.g. "seri". */
  package: string;
  /** The operation id, e.g. "seri.articles.build". */
  operation: string;
  /** The project it ran on, "owner/slug". */
  project: string;
  /** A same-site page showing the result, when the operation returned one. */
  url?: string;
}

function dispatchOn(target: Window, detail: StepDoneDetail): void {
  // The target realm's own constructor, so listeners there see a normal event.
  const Ctor = (target as Window & typeof globalThis).CustomEvent ?? CustomEvent;
  target.dispatchEvent(new Ctor(STEP_DONE_EVENT, { detail }));
}

/** Tell this window and, if same-origin, the page around the pane. */
export function dispatchStepDone(
  detail: StepDoneDetail,
  win: Window = window,
): number {
  let delivered = 0;
  dispatchOn(win, detail);
  delivered += 1;
  if (win.parent && win.parent !== win) {
    try {
      dispatchOn(win.parent, detail);
      delivered += 1;
    } catch {
      // A cross-origin parent is not ours to notify.
    }
  }
  return delivered;
}
