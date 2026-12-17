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
// The whole conversation, bounded; the server trims it to the token budget of
// the model serving the turn (views/chat_prompt.py _history_messages).
export const MAX_HISTORY = 200;
export const MAX_HISTORY_CHARS = 8000;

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
/** ``[destinationId, project]`` of a message's history scope, or ``null``. */
export function parseHistoryScope(
  scope: string | undefined,
): [string, string] | null {
  try {
    const parsed: unknown = JSON.parse(scope ?? "");
    if (Array.isArray(parsed) && parsed.length === 2) {
      return [String(parsed[0] ?? ""), String(parsed[1] ?? "")];
    }
  } catch {
    /* not a scope */
  }
  return null;
}

/**
 * The turns sent with a new question: those in the same project as
 * *historyScope*. A change of AI model keeps the conversation (the new model
 * gets the whole history); a change of project starts a new one.
 */
export function collectHistory(
  messagesEl: HTMLElement | null,
  historyScope: string,
): HistoryTurn[] {
  if (!messagesEl) return [];
  const project = parseHistoryScope(historyScope)?.[1];
  const turns: HistoryTurn[] = [];
  messagesEl
    .querySelectorAll<HTMLElement>(
      ".stx-shell-ai-msg.user, .stx-shell-ai-msg.assistant",
    )
    .forEach((el) => {
      const scope = parseHistoryScope(el.dataset.historyScope);
      if (!scope || project === undefined || scope[1] !== project) return;
      const text = (el.innerText || el.textContent || "").trim();
      if (!text) return;
      const role = el.classList.contains("user") ? "user" : "assistant";
      turns.push({ role, text: text.slice(0, MAX_HISTORY_CHARS) });
    });
  return turns.slice(-MAX_HISTORY);
}

/** The AI model of the newest answered turn in *project*, or ``null``. */
export function lastDestination(
  messagesEl: HTMLElement | null,
  project: string,
): string | null {
  if (!messagesEl) return null;
  const scoped = [
    ...messagesEl.querySelectorAll<HTMLElement>(
      ".stx-shell-ai-msg.user, .stx-shell-ai-msg.assistant",
    ),
  ]
    .map((el) => parseHistoryScope(el.dataset.historyScope))
    .filter((scope): scope is [string, string] => scope?.[1] === project);
  return scoped.length ? scoped[scoped.length - 1][0] : null;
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
