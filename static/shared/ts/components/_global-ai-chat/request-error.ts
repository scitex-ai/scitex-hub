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

export async function renderRequestError(
  errEl: HTMLElement,
  resp: Response,
): Promise<void> {
  const fallback = `Request failed: ${resp.status}`;
  try {
    renderErrorBody(errEl, (await resp.json()) as ChatErrorBody, fallback);
  } catch {
    errEl.textContent = fallback;
  }
}
