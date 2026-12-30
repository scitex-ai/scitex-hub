/**
 * The neutral line the pane shows when tools were left out of a turn, and why
 * (``unavailable`` stream events; ADR-0005 D2): 「プロジェクトが選択されて
 * いないため、AI は次を使えません: …」. Never silent, never repeated: a line
 * with the same text as the newest one already shown is not added again, so
 * it reappears only when what is unavailable changes.
 */

export const UNAVAILABLE_CLASS = "stx-shell-ai-unavailable";

/** Add the line before the answer *msgEl*; returns whether it was added. */
export function showUnavailable(
  messagesEl: HTMLElement,
  msgEl: HTMLElement,
  text: string,
): boolean {
  const sentence = text.trim();
  if (!sentence) return false;
  const shown = messagesEl.querySelectorAll<HTMLElement>(`.${UNAVAILABLE_CLASS}`);
  const newest = shown[shown.length - 1];
  if (newest && newest.textContent === sentence) return false;
  const note = document.createElement("div");
  note.className = `stx-shell-ai-msg note ${UNAVAILABLE_CLASS}`;
  note.setAttribute("role", "status");
  note.textContent = sentence;
  if (msgEl.parentElement === messagesEl) messagesEl.insertBefore(note, msgEl);
  else messagesEl.appendChild(note);
  return true;
}
