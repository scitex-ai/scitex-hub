/**
 * The chat inside the agent panel (/chat/?embed=1&ctx_path=…): one
 * conversation per page, prior turns sent with a new message, the panel told
 * when the user sends, and the newest answer shown from its start.
 *
 * Pure helpers plus small DOM reads; wiring in chat-mode.ts and
 * sessions-panel.ts.
 */

import { EMBED_SENT_MESSAGE } from "../_site-dock/chat-float";
import { pageName } from "../_site-dock/agent-panel-state";

export { EMBED_SENT_MESSAGE };

/** localStorage key prefix: the conversation kept for one page. */
export const PAGE_SESSION_PREFIX = "stx-agent-conversation:";

/** Prior turns sent back with a new message. */
export const MAX_HISTORY = 6;
export const MAX_HISTORY_CHARS = 1500;

export interface HistoryTurn {
  role: "user" | "assistant";
  text: string;
}

/** The page the embedded chat answers about, or null outside the panel. */
export function embedPagePath(search: string): string | null {
  const qs = new URLSearchParams(search);
  if (qs.get("embed") !== "1") return null;
  const path = qs.get("ctx_path");
  return path && path.startsWith("/") ? path.slice(0, 200) : null;
}

/** The name of the page's conversation: the page's own name. */
export function embedPageTitle(search: string): string | null {
  const path = embedPagePath(search);
  if (!path) return null;
  return pageName(new URLSearchParams(search).get("ctx_title") ?? "", path);
}

/**
 * The page's conversation among the user's sessions (newest first): the one
 * this browser kept for the page, else the newest one named after the page
 * (the same page on another device), else none.
 */
export function pageConversationId(
  sessions: Array<{ id: number; title: string }>,
  kept: number | null,
  title: string | null,
): number | null {
  if (kept && sessions.some((s) => s.id === kept)) return kept;
  return sessions.find((s) => title && s.title === title)?.id ?? null;
}

export function pageSessionKey(path: string): string {
  return PAGE_SESSION_PREFIX + path;
}

export function readPageSession(
  storage: Pick<Storage, "getItem">,
  path: string,
): number | null {
  try {
    const id = Number.parseInt(storage.getItem(pageSessionKey(path)) ?? "", 10);
    return Number.isFinite(id) && id > 0 ? id : null;
  } catch {
    return null;
  }
}

export function writePageSession(
  storage: Pick<Storage, "setItem" | "removeItem">,
  path: string,
  id: number | null,
): void {
  try {
    if (id) storage.setItem(pageSessionKey(path), String(id));
    else storage.removeItem(pageSessionKey(path));
  } catch {
    /* storage unavailable: the page just starts a new conversation */
  }
}

/** The last turns shown in ``messagesEl``, oldest first, bounded in size. */
export function collectHistory(
  messagesEl: HTMLElement | null,
  historyScope: string,
): HistoryTurn[] {
  if (!messagesEl) return [];
  const turns: HistoryTurn[] = [];
  messagesEl
    .querySelectorAll<HTMLElement>(
      ".stx-shell-ai-msg.user, .stx-shell-ai-msg.assistant",
    )
    .forEach((el) => {
      if (el.dataset.historyScope !== historyScope) return;
      const text = (el.innerText || el.textContent || "").trim();
      if (!text) return;
      const role = el.classList.contains("user") ? "user" : "assistant";
      turns.push({ role, text: text.slice(0, MAX_HISTORY_CHARS) });
    });
  return turns.slice(-MAX_HISTORY);
}

/** Tell the agent panel the user sent a message (it grows to show the answer). */
export function notifyParentSent(win: Window = window): boolean {
  if (win.parent === win || embedPagePath(win.location.search) === null) {
    return false;
  }
  win.parent.postMessage({ type: EMBED_SENT_MESSAGE }, win.location.origin);
  return true;
}

/** Scroll ``container`` so the top of ``el`` sits just below its top edge. */
export function scrollToStart(
  container: HTMLElement,
  el: HTMLElement,
  gap = 8,
): number {
  const offset =
    el.getBoundingClientRect().top - container.getBoundingClientRect().top;
  container.scrollTop = Math.max(0, container.scrollTop + offset - gap);
  return container.scrollTop;
}

/**
 * Track whether the user is at the bottom of ``container`` (within 40 px) and
 * scroll new content into view only then, so reading earlier text is not
 * interrupted by a streaming answer.
 */
export function followBottom(
  container: HTMLElement | null,
  atBottom: () => boolean,
  setAtBottom: (value: boolean) => void,
): void {
  if (!container) return;
  container.addEventListener("scroll", () => {
    setAtBottom(
      container.scrollHeight - container.scrollTop - container.clientHeight < 40,
    );
  });
  new MutationObserver(() => {
    if (atBottom()) container.scrollTop = 999999;
  }).observe(container, { childList: true, subtree: true });
}

/**
 * Keep a restored conversation at its bottom while images load or fail and
 * shift the layout (re-applied every 100 ms for ``ms``).
 */
export function keepAtBottom(container: HTMLElement, ms = 3000): void {
  container.scrollTop = 999999;
  const iv = setInterval(() => {
    container.scrollTop = 999999;
  }, 100);
  setTimeout(() => clearInterval(iv), ms);
}
