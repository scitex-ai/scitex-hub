/**
 * The owner's "Share" action in a mounted app's SDK AppHeader (Writer, Live Paper).
 *
 * The hub stamps the target on <body data-stx-share-url="..."> only for the
 * project owner (apps/infra/project_app/services/share_action.py). This module
 * adds the action through the AppHeader's public API (`stxAppHeader.get()`,
 * `buildAction`, `addAction`), so it looks and behaves like the header's
 * other actions. No attribute, no action.
 */

const ATTRIBUTE = "data-stx-share-url";
const ACTION_ID = "share";
const MAX_TRIES = 50; // the header mounts on DOMContentLoaded; ~5 s at most
const RETRY_MS = 100;

interface HeaderAction {
  id: string;
  label: string;
  href: string;
}

interface AppHeaderLike {
  buildAction(action: HeaderAction): HTMLElement;
  addAction(element: HTMLElement): void;
}

type HeaderWindow = Window & {
  stxAppHeader?: { get(): AppHeaderLike | null };
};

/** True when done (added, already there, or nothing to add). */
function addShareAction(): boolean {
  const href = document.body?.getAttribute(ATTRIBUTE);
  if (!href) return true;
  if (document.querySelector(`[data-stx-action="${ACTION_ID}"]`)) return true;
  const header = (window as HeaderWindow).stxAppHeader?.get() ?? null;
  if (!header) return false;
  const action = header.buildAction({ id: ACTION_ID, label: "Share", href });
  action.setAttribute("title", "Share this project");
  action.setAttribute("aria-label", "Share this project");
  header.addAction(action);
  return true;
}

let tries = 0;
function attempt(): void {
  if (addShareAction() || ++tries >= MAX_TRIES) return;
  window.setTimeout(attempt, RETRY_MS);
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", attempt);
} else {
  attempt();
}

export { addShareAction };
