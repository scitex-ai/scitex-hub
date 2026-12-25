/** The whole conversation as text: copy it, or print it. */

import { copyText } from "./message-actions";

/** "You: …" / "AI: …" lines of every message in the panel. */
export function transcriptText(messagesEl: HTMLElement): string {
  const lines: string[] = [];
  messagesEl.querySelectorAll<HTMLElement>(".stx-shell-ai-msg").forEach((el) => {
    const role = el.classList.contains("user") ? "You" : "AI";
    const clone = el.cloneNode(true) as HTMLElement;
    clone.querySelectorAll(".stx-shell-ai-msg-copy").forEach((b) => b.remove());
    lines.push(`${role}: ${(clone.innerText || clone.textContent || "").trim()}`);
  });
  return lines.join("\n\n");
}

export async function copyTranscript(messagesEl: HTMLElement): Promise<boolean> {
  return copyText(transcriptText(messagesEl));
}

/** Print the conversation through the browser's print dialog. */
export function printTranscript(): void {
  document.body.classList.add("scitex-print-chat");
  window.print();
  document.body.classList.remove("scitex-print-chat");
}
