/**
 * The line that says the chosen AI records the conversation.
 *
 * The server writes the sentence in the user's language (`record_notice` of
 * GET /apps/llm/api/model/) for a destination that keeps turn records. It
 * stands under the destination from the moment one is chosen, so it is read
 * before anything is sent; a request says it was shown, and the server sends
 * nothing to such a destination without that.
 */

const SELECTOR = "[data-ai-record-notice]";

/** Show *text* right after the destination badge; no text removes the line. */
export function showRecordNotice(badge: HTMLElement, text?: string): void {
  badge.parentElement?.querySelector(SELECTOR)?.remove();
  if (!text) return;
  const line = document.createElement("span");
  line.className = "stx-assistant-record-notice";
  line.dataset.aiRecordNotice = "";
  line.textContent = text;
  badge.after(line);
}

/** Whether the page shows the notice now. */
export function recordNoticeShown(doc: Document = document): boolean {
  return doc.querySelector(SELECTOR) !== null;
}
