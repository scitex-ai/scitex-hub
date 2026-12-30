/**
 * The line under an answer that ended at the AI's output limit (``cut_off``
 * stream event), and its "Continue" button.
 *
 * It is the pane's own sentence, in the user's language from the server. It
 * stands beside the answer's bubble, not in it, and is saved as a ``note``: a
 * reload shows it again, and the AI never reads it as its own words. The button
 * is drawn for the newest answer only; it sends one message, on a click.
 */

import { appendRetryButton } from "./message-actions";

export interface CutOff {
  text: string;
  /** Only when a part of the answer can be read. */
  continueLabel?: string;
  continuePrompt?: string;
}

export function asCutOff(event: Record<string, unknown>): CutOff | undefined {
  const text = (key: string): string | undefined =>
    typeof event[key] === "string" && event[key] ? (event[key] as string) : undefined;
  const line = text("text");
  if (!line) return undefined;
  return {
    text: line,
    continueLabel: text("continue_label"),
    continuePrompt: text("continue_prompt"),
  };
}

export function showCutOff(noteEl: HTMLElement, cutOff: CutOff): void {
  noteEl.setAttribute("role", "status");
  noteEl.textContent = cutOff.text;
  if (!cutOff.continueLabel || !cutOff.continuePrompt) return;
  appendRetryButton(noteEl, cutOff.continuePrompt, cutOff.continueLabel);
  const button = noteEl.querySelector<HTMLElement>("[data-retry]");
  if (button) button.dataset.continue = "";
}

/** An older answer is not continued: the conversation has gone on. */
export function removeContinueButtons(messagesEl: HTMLElement): void {
  messagesEl.querySelectorAll("[data-continue]").forEach((el) => el.remove());
}
