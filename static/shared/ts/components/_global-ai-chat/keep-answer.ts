/** An answer that has ended is kept: its copy icon, and its conversation's record. */

import { appendCopyButton } from "./message-actions";
import type { SessionsPanel } from "./sessions-panel";
import type { StreamedAnswer } from "./stream-handler";

/**
 * Save the answer in *msgEl* with the conversation, then the line about a
 * cut-off one, so that a reload shows them in this order. An answer that was
 * stopped before a word could be read leaves no empty bubble and is not saved.
 */
export async function keepAnswer(
  msgEl: HTMLElement,
  { answer, succeeded, steps, contextUsage, cutOff }: StreamedAnswer,
  historyScope: string,
  sessions: SessionsPanel | null,
): Promise<void> {
  if (cutOff && !answer && !msgEl.textContent?.trim()) {
    msgEl.remove();
  } else {
    const text = answer || msgEl.textContent || "";
    if (succeeded) appendCopyButton(msgEl, answer || msgEl.innerText || "");
    const scope = succeeded ? historyScope : undefined;
    await sessions?.saveMessage("assistant", text, steps, undefined, scope, contextUsage);
  }
  if (cutOff) await sessions?.saveMessage("note", cutOff.text);
}
