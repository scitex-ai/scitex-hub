/**
 * One small line under an answer that is not a part of it (``hint`` stream
 * events): what this AI does well, with links to an own key and to the plans.
 * The server sends it once per conversation; it is not saved and not sent back.
 */

import { fixExternalLinks, renderMarkdown } from "./markdown-render";

export const HINT_CLASS = "stx-shell-ai-hint";

/** Add the line after the answer *msgEl* (never in it: an answer is sent back). */
export function showHint(msgEl: HTMLElement, text: unknown): boolean {
  if (typeof text !== "string" || !text.trim()) return false;
  const note = document.createElement("div");
  note.className = `stx-shell-ai-msg note ${HINT_CLASS}`;
  note.setAttribute("role", "note");
  note.innerHTML = renderMarkdown(text.trim());
  fixExternalLinks(note);
  msgEl.after(note);
  return true;
}
