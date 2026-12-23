/**
 * 「ここでできること」 / "What can I do here?" — the fixed tab in the chat's
 * tab row (templates/global_base_partials/workspace_ai_pane.html).
 *
 * The tab shows the page's capabilities list (server-rendered by
 * ``{% page_capabilities_tab %}``, the same rows as the welcome screen) in
 * place of the conversation. A conversation tab, "+", the tab itself again,
 * or a new message brings the conversation back. An action in the list asks
 * its question exactly as on the welcome screen; an app link navigates.
 */

/** The question a tapped "What can I do here?" item asks, or null. */
export function capabilityPrompt(target: EventTarget | null): string | null {
  if (!(target instanceof Element)) return null;
  const item = target.closest<HTMLElement>("[data-capability-prompt]");
  const prompt = item?.dataset.capabilityPrompt?.trim();
  return prompt ? prompt : null;
}

/** Put ``message`` in the AI chat's box and send it (the user's tap). */
export function sendToAiChat(message: string, root: Document = document): void {
  const chatModeBtn = root.querySelector<HTMLElement>(
    '.stx-shell-ai-mode-btn[data-mode="chat"]',
  );
  if (chatModeBtn && !chatModeBtn.classList.contains("active")) {
    chatModeBtn.click();
  }
  const aiInput = root.getElementById(
    "stx-shell-ai-input",
  ) as HTMLTextAreaElement | null;
  const aiSend = root.getElementById(
    "stx-shell-ai-send",
  ) as HTMLButtonElement | null;
  if (!aiInput) return;
  aiInput.value = message;
  aiInput.dispatchEvent(new Event("input", { bubbles: true }));
  setTimeout(() => aiSend?.click(), 100);
}

export interface CapabilitiesTab {
  /** Show the list (true) or the conversation (false). */
  show(open: boolean): void;
  isOpen(): boolean;
}

/** Wire the tab in ``root``; null when the pane has none (guest, no chat). */
export function initCapabilitiesTab(
  root: Document = document,
): CapabilitiesTab | null {
  const tab = root.querySelector<HTMLElement>("[data-capabilities-tab]");
  const panel = root.querySelector<HTMLElement>("[data-capabilities-panel]");
  const bar = tab?.closest<HTMLElement>(".stx-shell-ai-sessions-bar");
  if (!tab || !panel || !bar) return null;
  const messages = root.getElementById("stx-shell-ai-messages");

  const show = (open: boolean): void => {
    tab.classList.toggle("active", open);
    tab.setAttribute("aria-selected", String(open));
    bar.classList.toggle("capabilities-open", open);
    panel.hidden = !open;
    if (messages) messages.hidden = open;
  };
  const isOpen = (): boolean => !panel.hidden;

  bar.addEventListener("click", (event) => {
    const target = event.target;
    if (!(target instanceof Element)) return;
    if (target.closest("[data-capabilities-tab]")) {
      show(!isOpen());
    } else if (
      target.closest(".stx-shell-ai-session-item, .stx-shell-ai-new-chat") ||
      // The list's own "New chat" tab, before there is a conversation.
      target.matches(".stx-shell-ai-sessions-list")
    ) {
      show(false);
    }
  });

  panel.addEventListener("click", (event) => {
    const prompt = capabilityPrompt(event.target);
    if (!prompt) return;
    event.preventDefault();
    show(false);
    sendToAiChat(prompt, root);
  });

  // A message sent from the box while the list is open: show its answer.
  if (messages) {
    new MutationObserver((records) => {
      const added = records.some((r) =>
        [...r.addedNodes].some(
          (n) => n instanceof Element && n.classList.contains("stx-shell-ai-msg"),
        ),
      );
      if (added && isOpen()) show(false);
    }).observe(messages, { childList: true });
  }

  return { show, isOpen };
}
