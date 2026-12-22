/** Confirm cards of calls still waiting for the user, drawn again after a reload. */

import { appendConfirmButton } from "./message-actions";

interface PendingConfirmation {
  token: string;
  name: string;
  question?: string;
  button?: string;
  cancel?: string;
}

/**
 * The page's still-pending confirmations (``data-ai-pending-confirmations``),
 * drawn again under the newest answer (or a new one). Returns that element.
 */
export function drawPendingConfirmations(
  messagesEl: HTMLElement,
  last: HTMLElement | null,
  doc: Document = document,
): HTMLElement | null {
  let cards: PendingConfirmation[] = [];
  try {
    const raw = doc.querySelector("[data-ai-pending-confirmations]")?.textContent;
    cards = raw ? (JSON.parse(raw) as PendingConfirmation[]) : [];
  } catch {
    cards = [];
  }
  cards = cards.filter((c) => typeof c?.token === "string" && c.token.length >= 16);
  if (!cards.length) return null;
  const host =
    last ??
    Object.assign(document.createElement("div"), {
      className: "stx-shell-ai-msg assistant",
    });
  if (!last) messagesEl.appendChild(host);
  for (const card of cards) {
    if (host.querySelector(`[data-confirm-token="${card.token}"]`)) continue;
    appendConfirmButton(
      host,
      card.token,
      card.name,
      card.question,
      card.button,
      card.cancel,
    );
  }
  return host;
}
