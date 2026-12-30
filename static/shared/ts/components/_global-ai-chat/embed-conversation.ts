/**
 * The chat inside the agent panel (/chat/?embed=1&ctx_path=…): one
 * conversation per project, whichever app is open beside it (operator
 * 2026-12-18: per research project, not per app); without a project, one per
 * page. Prior turns are sent with a new message, the panel is told
 * when the user sends, and the newest answer shown from its start.
 *
 * Pure helpers plus small DOM reads; wiring in chat-mode.ts and
 * sessions-panel.ts.
 */

import { EMBED_SENT_MESSAGE } from "../_site-dock/chat-float";
import { pageName } from "../_site-dock/agent-panel-state";

export { EMBED_SENT_MESSAGE };

/** localStorage key prefix: the conversation kept for one project or page. */
export const PAGE_SESSION_PREFIX = "stx-agent-conversation:";

/** Prior turns sent back with a new message. */
// The whole conversation, bounded; the server trims it to the token budget of
// the model serving the turn (views/chat_prompt.py _history_messages).
export const MAX_HISTORY = 200;
export const MAX_HISTORY_CHARS = 8000;
/** Between the start and the end of an answer that is longer than that. */
const LEFT_OUT = "\n[…]\n";

export interface HistoryTurn {
  role: "user" | "assistant";
  text: string;
  /** The AI it was exchanged with; the server decides by it who may get it. */
  destination_id?: string;
  /** That AI's clearance then (a grade); "" when the message states none. */
  clearance?: string;
}

/** The page the embedded chat answers about, or null outside the panel. */
export function embedPagePath(search: string): string | null {
  const qs = new URLSearchParams(search);
  if (qs.get("embed") !== "1") return null;
  const path = qs.get("ctx_path");
  return path && path.startsWith("/") ? path.slice(0, 200) : null;
}

/** The project the panel was opened for ("owner/project"), or null. */
function embedProject(search: string): string | null {
  return new URLSearchParams(search).get("project")?.trim() || null;
}

/**
 * What the panel's conversation belongs to, or null outside the panel: the
 * project, so it goes on when the user moves from Scholar to Writer; the page
 * where no project is selected. "@" keeps a project apart from a page's path.
 */
export function embedConversationPlace(search: string): string | null {
  const path = embedPagePath(search);
  if (!path) return null;
  const project = embedProject(search);
  return project ? `@${project}` : path;
}

/** The name of the panel's conversation: the project, else the page's name. */
export function embedConversationTitle(search: string): string | null {
  const path = embedPagePath(search);
  if (!path) return null;
  const project = embedProject(search);
  if (project) return project;
  return pageName(new URLSearchParams(search).get("ctx_title") ?? "", path);
}

/**
 * The panel's conversation among the user's sessions (newest first): the one
 * this browser kept for the project or page, else the newest one named after it
 * (the same project on another device), else none.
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

/**
 * Kept for a page after 「新しい会話」 until its first message makes the
 * session: the page's new conversation is empty, not "none kept". Without it
 * a reload fell back to the session named after the page (the old one) —
 * dev 2026-12-22.
 */
export const NEW_PAGE_CONVERSATION = "new";

/** The user started a new conversation on this page; none is made yet. */
export function startNewPageConversation(
  storage: Pick<Storage, "setItem">,
  path: string,
): void {
  try {
    storage.setItem(pageSessionKey(path), NEW_PAGE_CONVERSATION);
  } catch {
    /* storage unavailable: a reload reopens the page's conversation */
  }
}

/** True when the user started a new, still empty, conversation on the page. */
export function startedNewPageConversation(
  storage: Pick<Storage, "getItem">,
  path: string,
): boolean {
  try {
    return storage.getItem(pageSessionKey(path)) === NEW_PAGE_CONVERSATION;
  } catch {
    return false;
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

/**
 * The conversation goes along to a page of a project that the assistant opens.
 *
 * A conversation belongs to a project or a page. One begun on a page without a
 * project ("new project") was gone when the assistant opened the finished paper:
 * the answer "your PDF is ready" stood in the conversation of the page before
 * (dev 2026-12-25). It is kept for that project from now on.
 */
export function carryConversation(
  storage: Pick<Storage, "setItem" | "removeItem">,
  url: string,
  id: number | null,
): void {
  const project = new URL(url, window.location.origin).searchParams.get("project")?.trim();
  if (id && project) writePageSession(storage, `@${project}`, id);
}

/** The last turns shown in ``messagesEl``, oldest first, bounded in size. */
/** ``[destinationId, project]`` of a message's history scope, or ``null``. */
export function parseHistoryScope(
  scope: string | undefined,
): [string, string] | null {
  try {
    const parsed: unknown = JSON.parse(scope ?? "");
    if (Array.isArray(parsed) && (parsed.length === 2 || parsed.length === 3)) {
      return [String(parsed[0] ?? ""), String(parsed[1] ?? "")];
    }
  } catch {
    /* not a scope */
  }
  return null;
}

/** The AI's clearance when the message was exchanged; "" on older messages. */
function scopeClearance(scope: string | undefined): string {
  try {
    const parsed: unknown = JSON.parse(scope ?? "");
    if (Array.isArray(parsed) && typeof parsed[2] === "string") return parsed[2];
  } catch {
    /* not a scope */
  }
  return "";
}

/** What the pane adds to a bubble: steps, cards, links, buttons. Never sent back. */
const PANE_PARTS = [
  ".stx-shell-ai-tools",
  ".stx-shell-ai-msg-confirm",
  ".stx-shell-ai-msg-open",
  ".stx-shell-ai-msg-copy",
  ".stx-shell-ai-error-retry",
  ".stx-shell-ai-error-action",
  ".stx-shell-ai-waiting",
  ".stx-shell-ai-file-op",
].join(",");

/**
 * The words of a message, without what the pane added to its bubble. Sent back
 * as the AI's own words, step lines ("Edit the article · done 4.4 s") taught it
 * to write such lines instead of running the step (dev, 2026-12-23).
 * The parts are taken out for the reading only: ``innerText`` keeps the line
 * breaks of what is on the page.
 */
function ownWords(el: HTMLElement): string {
  const places = [...el.querySelectorAll<HTMLElement>(PANE_PARTS)].map((part) => {
    const place = document.createComment("");
    part.replaceWith(place);
    return { part, place };
  });
  try {
    return (el.innerText || el.textContent || "").trim();
  } finally {
    // Backwards: a part inside another one goes back into it first.
    for (const { part, place } of places.reverse()) place.replaceWith(part);
  }
}

/**
 * A turn's text, at most ``MAX_HISTORY_CHARS``. The newest answer keeps its end
 * too: "continue" goes on from there (views/chat_prompt.py does the same).
 */
function bounded(turn: HistoryTurn, newest: boolean): string {
  if (turn.text.length <= MAX_HISTORY_CHARS) return turn.text;
  if (!newest || turn.role !== "assistant")
    return turn.text.slice(0, MAX_HISTORY_CHARS);
  const half = Math.floor((MAX_HISTORY_CHARS - LEFT_OUT.length) / 2);
  return turn.text.slice(0, half) + LEFT_OUT + turn.text.slice(-half);
}

/**
 * The turns sent with a new question: those in the same project as
 * *historyScope*, each with the AI it was exchanged with. The server leaves out
 * what the new AI may not receive (assistant/history_clearance.py). A change of
 * project starts a new conversation.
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
      const text = ownWords(el);
      if (!text) return;
      const role = el.classList.contains("user") ? "user" : "assistant";
      turns.push({
        role,
        text,
        destination_id: scope[0],
        clearance: scopeClearance(el.dataset.historyScope),
      });
    });
  return turns.slice(-MAX_HISTORY).map((turn, i, all) => ({
    ...turn,
    text: bounded(turn, i === all.length - 1),
  }));
}

/** ``[destinationId, project]`` of the newest answered turn, or ``null``. */
export function lastScope(messagesEl: HTMLElement | null): [string, string] | null {
  if (!messagesEl) return null;
  const scoped = [
    ...messagesEl.querySelectorAll<HTMLElement>(
      ".stx-shell-ai-msg.user, .stx-shell-ai-msg.assistant",
    ),
  ]
    .map((el) => parseHistoryScope(el.dataset.historyScope))
    .filter((scope): scope is [string, string] => scope !== null);
  return scoped.length ? scoped[scoped.length - 1] : null;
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
