/**
 * The line that says the chosen AI records the conversation.
 *
 * The server writes the sentence in the user's language (`record_notice` of
 * GET /apps/llm/api/model/) for a destination that keeps turn records. It
 * stands under the destination from the moment one is chosen, so it is read
 * before anything is sent; a request says it was shown, and the server sends
 * nothing to such a destination without that.
 */

const RECORD = "data-ai-record-notice";
const DAYS = "data-ai-record-days";
const ACCESS = "data-ai-access-notice";

function showLine(badge: HTMLElement, marker: string, text?: string): void {
  badge.parentElement?.querySelector(`[${marker}]`)?.remove();
  if (!text) return;
  const line = document.createElement("span");
  line.className = "stx-assistant-record-notice";
  line.setAttribute(marker, "");
  line.textContent = text;
  badge.after(line);
}

/**
 * Show *text* right after the destination badge; no text removes the line.
 * ``days``: how long this AI's records, and the messages, are kept.
 */
export function showRecordNotice(
  badge: HTMLElement,
  text?: string,
  days?: number,
): void {
  showLine(badge, RECORD, text);
  badge.parentElement
    ?.querySelector(`[${RECORD}]`)
    ?.setAttribute(DAYS, String(days ?? ""));
}

/**
 * When a message sent now to the shown AI is no longer kept (ms since 1970);
 * undefined when that AI records nothing.
 */
export function keptUntil(
  now = Date.now(),
  doc: Document = document,
): number | undefined {
  const line = doc.querySelector(`[${RECORD}]`);
  if (!line) return undefined;
  const days = Number(line.getAttribute(DAYS)) || 365;
  return now + days * 86_400_000;
}

/** Why this account has no AI it may use; no text removes the line. */
export function showAccessNotice(badge: HTMLElement, text?: string): void {
  showLine(badge, ACCESS, text);
}

/** Whether the page shows the record notice now. */
export function recordNoticeShown(doc: Document = document): boolean {
  return doc.querySelector(`[${RECORD}]`) !== null;
}
