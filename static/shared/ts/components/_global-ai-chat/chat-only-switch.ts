/**
 * "Can act" / "Conversation only" in the pane's bar
 * (templates/chat/partials/chat_only_switch.html): the account's own setting,
 * the same one as in the settings (AI Providers). The server stores it and
 * enforces it on every turn (llm_app/assistant/chat_only.py).
 *
 * The button shows only what the server answered. While that is not known (a
 * lost connection, a lost login) it says so, never "Conversation only". Coming
 * back to the page reads it again: it may have been changed elsewhere.
 */

import { getCsrfToken } from "../../utils/csrf";

export const ASSISTANT_SETTINGS_URL = "/api/v1/hub/assistant-settings/me";

/** The stored setting, after storing *wanted* when given; null when unknown. */
async function askServer(wanted?: boolean): Promise<boolean | null> {
  try {
    const resp = await fetch(ASSISTANT_SETTINGS_URL, {
      credentials: "same-origin",
      cache: "no-store",
      ...(wanted !== undefined && {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrfToken(),
          "Idempotency-Key": crypto.randomUUID(),
        },
        body: JSON.stringify({ chat_only: wanted }),
      }),
    });
    const body = (await resp.json()) as { data?: { chat_only?: unknown } };
    const stored = body.data?.chat_only;
    return resp.ok && typeof stored === "boolean" ? stored : null;
  } catch (error) {
    console.error("[AI Chat] assistant setting:", error);
    return null;
  }
}

export function initChatOnlySwitch(root: Document = document): void {
  const button = root.querySelector<HTMLButtonElement>("[data-ai-chat-only]");
  if (!button) return;
  const words = button.dataset;
  let stored: boolean | null = button.getAttribute("aria-pressed") === "true";
  let asking = false;

  function show(value: boolean | null): void {
    stored = value;
    if (!button) return;
    button.setAttribute("aria-pressed", value === null ? "mixed" : String(value));
    const [label, hint] =
      value === null
        ? [words.labelUnknown, words.hintUnknown]
        : value
          ? [words.labelOn, words.hintOn]
          : [words.labelOff, words.hintOff];
    button.textContent = label ?? "";
    button.title = hint ?? "";
  }

  async function read(): Promise<void> {
    if (asking) return;
    asking = true;
    show(await askServer());
    asking = false;
  }

  async function press(): Promise<void> {
    if (stored === null) return read();
    if (asking) return;
    asking = true;
    const answer = await askServer(!stored);
    show(answer);
    asking = false;
    if (answer !== null) return;
    // It may or may not have been stored: show what the server has.
    await read();
    window.alert(words.textFailed);
  }

  button.addEventListener("click", () => void press());
  window.addEventListener("focus", () => void read());
  root.addEventListener("visibilitychange", () => {
    if (!root.hidden) void read();
  });
}
