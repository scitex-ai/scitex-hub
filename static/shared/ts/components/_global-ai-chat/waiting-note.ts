/**
 * One line in the answer bubble while the server waits out the AI provider's
 * per-minute limit (``waiting`` stream events): 「少しお待ちください
 * （混み合っています）…」. It goes away with the next event; only when the
 * server gives up does the pane show its error with a Retry button.
 */

const CLASS = "stx-shell-ai-waiting";

export function showWaiting(msgEl: HTMLElement, text: string): void {
  let note = msgEl.querySelector<HTMLElement>(`.${CLASS}`);
  if (!note) {
    note = document.createElement("div");
    note.className = CLASS;
    note.setAttribute("role", "status");
    msgEl.appendChild(note);
  }
  note.textContent = text;
}

export function clearWaiting(msgEl: HTMLElement): void {
  msgEl.querySelector(`.${CLASS}`)?.remove();
}
