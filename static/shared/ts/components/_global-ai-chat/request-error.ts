/** A failed chat request, written into its error bubble (with a settings link). */

import {
  parentNavigationPath,
  postParentNavigation,
} from "../_site-dock/embed-navigation";

export async function renderRequestError(
  errEl: HTMLElement,
  resp: Response,
): Promise<void> {
  try {
    const data = (await resp.json()) as {
      error?: string;
      message?: string;
      settings_url?: string;
    };
    const msg = data.message || data.error || `Request failed: ${resp.status}`;
    const settingsPath = parentNavigationPath(
      data.settings_url,
      window.location.origin,
    );
    if (!settingsPath) {
      errEl.textContent = msg;
      return;
    }
    errEl.textContent = msg + " ";
    const link = document.createElement("a");
    link.href = settingsPath;
    link.className = "stx-shell-ai-error-action";
    link.textContent = "Set up an AI provider";
    link.setAttribute("aria-label", "Open Settings, AI Providers");
    link.addEventListener("click", (event) => {
      if (
        event.button !== 0 ||
        event.metaKey ||
        event.ctrlKey ||
        event.shiftKey ||
        event.altKey
      )
        return;
      if (postParentNavigation(settingsPath)) {
        event.preventDefault();
      }
    });
    errEl.appendChild(link);
  } catch {
    errEl.textContent = `Request failed: ${resp.status}`;
  }
}
