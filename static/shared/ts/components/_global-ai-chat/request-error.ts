/** A failed chat request, written into its error bubble (with one action link). */

import {
  parentNavigationPath,
  postParentNavigation,
} from "../_site-dock/embed-navigation";

/** The sanitized error contract the chat endpoints send (JSON or SSE event). */
export interface ChatErrorBody {
  error?: string;
  message?: string;
  /** The one step that unblocks the reader, e.g. verifying their email. */
  action_url?: string;
  action_label?: string;
  /** Older contract: no provider configured, go to AI Providers. */
  settings_url?: string;
}

const SETTINGS_LABEL = "Set up an AI provider";

/** Write ``data`` into ``errEl``: the sentence, then at most one action link. */
export function renderErrorBody(
  errEl: HTMLElement,
  data: ChatErrorBody,
  fallback: string,
): void {
  const msg = data.message || data.error || fallback;
  const target = data.action_url || data.settings_url;
  const label = data.action_url ? data.action_label : SETTINGS_LABEL;
  const path = parentNavigationPath(target, window.location.origin);
  if (!path || !label) {
    errEl.textContent = msg;
    return;
  }
  errEl.textContent = msg + " ";
  const link = document.createElement("a");
  link.href = path;
  link.className = "stx-shell-ai-error-action";
  link.textContent = label;
  link.addEventListener("click", (event) => {
    if (
      event.button !== 0 ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey
    )
      return;
    // Inside the agent panel the page itself goes there, not the frame.
    if (postParentNavigation(path)) {
      event.preventDefault();
    }
  });
  errEl.appendChild(link);
}

/**
 * Whether the request failed because the user is no longer logged in: a
 * redirect (to the login page), 401, or a 403 that is not the endpoint's own
 * JSON refusal (a CSRF page after the session went away).
 */
export function isSignedOut(resp: Response): boolean {
  if (resp.type === "opaqueredirect" || resp.status === 401) return true;
  if (resp.redirected && /\/auth\/login\//.test(resp.url)) return true;
  if (resp.status !== 403) return false;
  return !(resp.headers.get("Content-Type") ?? "").includes("application/json");
}

/** The page's translated sentence and button for a lost login. */
function signedOutText(doc: Document): { text: string; button: string } {
  const el = doc.querySelector<HTMLElement>("[data-ai-login-expired]");
  return {
    text:
      el?.textContent?.trim() ||
      "Your login has expired. Reload the page and log in.",
    button: el?.dataset.reloadLabel?.trim() || "Reload",
  };
}

/** The lost-login line with a Reload button (the page then asks to log in). */
export function renderSignedOut(
  errEl: HTMLElement,
  doc: Document = document,
  reload: () => void = () => (window.top ?? window).location.reload(),
): void {
  const { text, button } = signedOutText(doc);
  errEl.textContent = text + " ";
  errEl.dataset.signedOut = "1";
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "stx-shell-ai-error-action";
  btn.textContent = button;
  btn.addEventListener("click", () => reload());
  errEl.appendChild(btn);
}

export async function renderRequestError(
  errEl: HTMLElement,
  resp: Response,
): Promise<void> {
  if (isSignedOut(resp)) {
    renderSignedOut(errEl);
    return;
  }
  const fallback = `Request failed: ${resp.status}`;
  try {
    renderErrorBody(errEl, (await resp.json()) as ChatErrorBody, fallback);
  } catch {
    errEl.textContent = fallback;
  }
}
