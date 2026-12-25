/**
 * Sessions Panel for AI Chat
 *
 * Manages chat sessions: list, create, rename, delete, switch, share.
 * Renders as a horizontal bar of session chips above the messages area.
 */

import { API_URLS } from "../../utils/api-urls";
import {
  embedConversationPlace,
  embedConversationTitle,
  pageConversationId,
  readPageSession,
  startNewPageConversation,
  startedNewPageConversation,
  writePageSession,
} from "./embed-conversation";
import type { ContextUsage } from "./context-usage";
import { startSessionRename } from "./session-rename";
import { type Session, type SessionMessage, getCsrf } from "./session-types";

/** A conversation's tab shows this much of its first question. */
const TAB_NAME_CHARS = 24;

/**
 * What a conversation's tab says. The stored title is often only the project
 * ("owner/project", the same for each of its conversations, by which another
 * device finds them) or a number ("C1"): then the first question names it.
 */
export function tabName(session: { title: string; preview?: string }): string {
  const first = (session.preview ?? "").replace(/\s+/g, " ").trim();
  const generic = /^([\w.-]+\/[\w.-]+|C\d+|New chat)$/.test(session.title);
  if (!first || !generic) return session.title;
  return first.length > TAB_NAME_CHARS ? `${first.slice(0, TAB_NAME_CHARS - 1)}…` : first;
}

/** What the pane says about deleting (translated in assistant_status.html). */
function deleteWords(): { label: string; one: string; many: string; failed: string } {
  const words = document.querySelector<HTMLElement>("[data-ai-delete-words]")?.dataset;
  return {
    label: words?.label || "Delete",
    one: words?.one || "Delete this conversation? It cannot be restored. Your files stay.",
    many:
      words?.many ||
      "Delete the selected conversations? They cannot be restored. Your files stay.",
    failed: words?.failed || "The conversation could not be deleted. Try again.",
  };
}

export class SessionsPanel {
  currentSessionId: number | null = null;
  private sessions: Session[] = [];
  private listEl: HTMLElement | null = null;
  private chatCounter = 0;
  private contextMenu: HTMLElement | null = null;
  private _pendingToken: string | null = null;
  /** Agent panel: the page whose one conversation this chat shows. */
  private place: string | null = null;
  private pageRestored = false;
  private selectedIds: Set<number> = new Set();
  /** An answer is running (chat-mode.ts): no new chat, no delete, no switch. */
  private busy = false;
  private onSwitch:
    | ((messages: SessionMessage[], sessionId: number) => void)
    | null = null;
  private onClear: (() => void) | null = null;
  private onShareChange: ((isShared: boolean, url: string) => void) | null =
    null;

  init(
    listEl: HTMLElement,
    onSwitch: (messages: SessionMessage[], sessionId: number) => void,
    onClear: () => void,
    onShareChange?: (isShared: boolean, url: string) => void,
  ): void {
    this.listEl = listEl;
    this.onSwitch = onSwitch;
    this.onClear = onClear;
    this.onShareChange = onShareChange || null;

    // New chat button — scope to the same parent as the sessions list
    // to avoid grabbing a duplicate button from a different template
    const newBtn =
      listEl.parentElement?.querySelector<HTMLButtonElement>(
        ".stx-shell-ai-new-chat",
      ) ?? document.querySelector<HTMLButtonElement>(".stx-shell-ai-new-chat");
    newBtn?.addEventListener("click", () => {
      if (!this.busy) this.newChat();
    });

    // Restore session: URL UUID > data attribute > sessionStorage
    const urlToken = document.body.getAttribute("data-chat-session-token");
    const urlPathMatch = window.location.pathname.match(
      /^\/chat\/([0-9a-f-]{36})\//,
    );
    this._pendingToken = urlPathMatch?.[1] || urlToken || null;
    // In the agent panel the conversation belongs to the project (or page).
    this.place = embedConversationPlace(window.location.search);
    const savedId = sessionStorage.getItem("scitex_ai_session_id");
    if (savedId && !this._pendingToken && !this.place) {
      this.currentSessionId = parseInt(savedId, 10);
    }

    // Dismiss context menu on click-outside
    document.addEventListener("click", () => this.dismissContextMenu());

    // Keyboard shortcuts for tabs
    document.addEventListener("keydown", (e) => {
      // Delete closes selected tabs
      if (e.key === "Delete" && this.selectedIds.size > 0) {
        e.preventDefault();
        void this.deleteSelected();
        return;
      }
      // Ctrl+Shift+Arrow navigates between tabs
      if (
        e.ctrlKey &&
        e.shiftKey &&
        (e.key === "ArrowLeft" || e.key === "ArrowRight")
      ) {
        e.preventDefault();
        this.navigateTab(e.key === "ArrowRight" ? 1 : -1);
      }
    });

    void this.loadSessions();
  }

  async loadSessions(): Promise<void> {
    try {
      const resp = await fetch(API_URLS.llm.sessions);
      if (!resp.ok) return;
      const data = (await resp.json()) as { sessions: Session[] };
      this.sessions = data.sessions;
      this.render(data.sessions);
      if (this.place) {
        this.restorePageConversation(data.sessions);
      } else if (data.sessions.length === 0) {
        // Auto-create C1 if no sessions exist (like T1 for console). Not in
        // the agent panel: it starts its conversation with the first message.
        await this.createSession("C1");
      }
      // Resolve pending UUID token from URL to numeric session ID
      if (this._pendingToken && data.sessions.length > 0) {
        const match = data.sessions.find(
          (s) => s.share_token === this._pendingToken,
        );
        if (match) {
          void this.switchSession(match.id);
        }
        this._pendingToken = null;
      }
    } catch {
      /* silent */
    }
  }

  /**
   * Reopen the project's (or page's) conversation once: the one kept for it,
   * else none. After 「新しい会話」 that is the new, empty one: no
   * older session is reopened until its first message creates it.
   */
  private restorePageConversation(sessions: Session[]): void {
    if (this.pageRestored || !this.place) return;
    this.pageRestored = true;
    if (startedNewPageConversation(window.localStorage, this.place)) return;
    const id = pageConversationId(
      sessions,
      readPageSession(window.localStorage, this.place),
      embedConversationTitle(window.location.search),
    );
    writePageSession(window.localStorage, this.place, id);
    if (id) void this.switchSession(id);
  }

  async createSession(title?: string): Promise<number | null> {
    try {
      const resp = await fetch(API_URLS.llm.sessions, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrf(),
        },
        body: JSON.stringify({ title: title || `C${this.chatCounter + 1}` }),
      });
      if (!resp.ok) return null;
      const session = (await resp.json()) as Session;
      this.currentSessionId = session.id;
      sessionStorage.setItem("scitex_ai_session_id", String(session.id));
      if (this.place)
        writePageSession(window.localStorage, this.place, session.id);
      this.updateChatUrl(session.share_token);
      void this.loadSessions();
      return session.id;
    } catch {
      return null;
    }
  }

  async switchSession(id: number): Promise<void> {
    // The running answer belongs to the conversation on screen.
    if (this.busy) return;
    try {
      const resp = await fetch(`${API_URLS.llm.sessions}${id}/messages/`);
      if (!resp.ok) return;
      const data = (await resp.json()) as {
        session_id: number;
        title: string;
        messages: SessionMessage[];
      };
      this.currentSessionId = id;
      sessionStorage.setItem("scitex_ai_session_id", String(id));
      // Use share_token (UUID) for URL
      const session = this.sessions.find((s) => s.id === id);
      if (session) this.updateChatUrl(session.share_token);
      this.onSwitch?.(data.messages, id);
      this.highlightActive();
      this.updateShareButton();
      // Auto-focus input after tab switch
      const page = document; // the page may be gone when the timer fires
      setTimeout(() => {
        const input = page.getElementById(
          "stx-shell-ai-input",
        ) as HTMLTextAreaElement | null;
        input?.focus();
      }, 100);
    } catch {
      /* silent */
    }
  }

  async saveMessage(
    role: string,
    text: string,
    toolsUsed?: SessionMessage["tools_used"],
    media?: Array<{ type: string; path: string; ext: string }>,
    historyScope?: string,
    contextUsage?: ContextUsage,
  ): Promise<void> {
    if (!this.currentSessionId) return;
    try {
      await fetch(
        `${API_URLS.llm.sessions}${this.currentSessionId}/messages/add/`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": getCsrf(),
          },
          body: JSON.stringify({
            role,
            text,
            history_scope: historyScope,
            tools_used: toolsUsed || [],
            media: media || [],
            context_usage: contextUsage,
          }),
        },
      );
      // Refresh session list to update titles/counts
      void this.loadSessions();
    } catch {
      /* silent */
    }
  }

  newChat(): void {
    this.currentSessionId = null;
    sessionStorage.removeItem("scitex_ai_session_id");
    // "+" in the agent panel: the project's conversation is now a new one, which
    // its next message creates; a reload keeps it (not the older one).
    if (this.place)
      startNewPageConversation(window.localStorage, this.place);
    this.onClear?.();
    this.highlightActive();
    this.updateShareButton();
  }

  setBusy(busy: boolean): void {
    this.busy = busy;
    this.showBusy();
  }

  private showBusy(): void {
    this.listEl?.parentElement
      ?.querySelectorAll(".stx-shell-ai-new-chat, .stx-shell-ai-session-del")
      .forEach((button) => button.setAttribute("aria-disabled", String(this.busy)));
  }

  getSessionId(): number | null {
    return this.currentSessionId;
  }

  /** Toggle sharing for the current session (called from share button) */
  async toggleShare(): Promise<void> {
    const s = this.getCurrentSession();
    if (!s) return;
    await this.setShared(s.id, !s.is_shared, s.share_token);
  }

  private getCurrentSession(): Session | null {
    if (!this.currentSessionId) return null;
    return this.sessions.find((s) => s.id === this.currentSessionId) || null;
  }

  private async setShared(
    id: number,
    shared: boolean,
    token: string,
  ): Promise<void> {
    try {
      await fetch(`${API_URLS.llm.sessions}${id}/`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrf(),
        },
        body: JSON.stringify({ is_shared: shared }),
      });
      // Update local state
      const s = this.sessions.find((sess) => sess.id === id);
      if (s) s.is_shared = shared;

      const url = `${window.location.origin}/llm/shared/${token}/`;
      if (shared) {
        await navigator.clipboard.writeText(url);
      }
      this.onShareChange?.(shared, url);
      this.updateShareButton();
      void this.loadSessions();
    } catch {
      /* silent */
    }
  }

  /** Update browser URL to reflect current chat session (UUID) */
  private updateChatUrl(token: string): void {
    if (!window.location.pathname.startsWith("/chat")) return;
    // The agent panel keeps its own address: it names the page it is about.
    if (new URLSearchParams(window.location.search).get("embed") === "1") return;
    const newUrl = `/chat/${token}/`;
    if (window.location.pathname !== newUrl) {
      history.replaceState({ chatSession: token }, "", newUrl);
    }
  }

  /** Toggle multi-selection on a session tab (Ctrl+Click) */
  private toggleSelect(id: number, chip: HTMLElement): void {
    if (this.selectedIds.has(id)) {
      this.selectedIds.delete(id);
      chip.classList.remove("selected");
    } else {
      this.selectedIds.add(id);
      chip.classList.add("selected");
    }
  }

  /** Clear all multi-selections */
  private clearSelection(): void {
    this.selectedIds.clear();
    this.listEl
      ?.querySelectorAll(".selected")
      .forEach((el) => el.classList.remove("selected"));
  }

  /** Navigate to next/previous tab (Ctrl+Shift+Arrow) */
  private navigateTab(direction: 1 | -1): void {
    if (this.sessions.length === 0) return;
    const idx = this.sessions.findIndex((s) => s.id === this.currentSessionId);
    const next = idx + direction;
    if (next >= 0 && next < this.sessions.length) {
      void this.switchSession(this.sessions[next].id);
    }
  }

  /** Delete all selected sessions */
  async deleteSelected(): Promise<void> {
    await this.deleteSessions([...this.selectedIds]);
  }

  private updateShareButton(): void {
    const btn = document.querySelector<HTMLButtonElement>(
      ".stx-shell-ai-share-btn",
    );
    if (!btn) return;
    const s = this.getCurrentSession();
    btn.classList.toggle("active", !!s?.is_shared);
    btn.title = s?.is_shared ? "Unshare conversation" : "Share conversation";
  }

  private render(sessions: Session[]): void {
    if (!this.listEl) return;
    this.listEl.innerHTML = "";

    // Update counter based on existing sessions
    this.chatCounter = sessions.length;

    for (const s of sessions) {
      const chip = document.createElement("div");
      chip.className = "stx-shell-ai-session-item";
      if (s.id === this.currentSessionId) chip.classList.add("active");
      if (s.is_shared) chip.classList.add("shared");
      chip.dataset.sessionId = String(s.id);

      // The first question in full, and what the conversation belongs to.
      chip.title = [s.preview, s.title].filter(Boolean).join("\n");

      const title = document.createElement("span");
      title.className = "stx-shell-ai-session-title";
      title.textContent = tabName(s);
      title.addEventListener("dblclick", (e) => {
        e.stopPropagation();
        this.startRename(chip, s.id, s.title);
      });

      const del = document.createElement("button");
      del.className = "stx-shell-ai-session-del";
      del.innerHTML = '<i class="fas fa-times"></i>';
      del.title = deleteWords().label;
      del.addEventListener("click", (e) => {
        e.stopPropagation();
        void this.deleteSessions([s.id]);
      });

      chip.appendChild(title);
      chip.appendChild(del);
      chip.addEventListener("click", (e) => {
        if (e.ctrlKey || e.metaKey) {
          // Multi-select toggle
          e.preventDefault();
          this.toggleSelect(s.id, chip);
        } else {
          this.clearSelection();
          void this.switchSession(s.id);
        }
      });

      // Right-click context menu
      chip.addEventListener("contextmenu", (e) => {
        e.preventDefault();
        e.stopPropagation();
        this.showContextMenu(e, s);
      });

      this.listEl.appendChild(chip);
    }

    this.showBusy();
    this.updateShareButton();
  }

  private showContextMenu(e: MouseEvent, s: Session): void {
    this.dismissContextMenu();

    const menu = document.createElement("div");
    menu.className = "stx-shell-ai-context-menu";
    menu.style.left = `${e.clientX}px`;
    menu.style.top = `${e.clientY}px`;

    const items: Array<{ label: string; icon: string; action: () => void }> = [
      {
        label: s.is_shared ? "Unshare" : "Share",
        icon: s.is_shared ? "fas fa-lock" : "fas fa-share-alt",
        action: () => void this.setShared(s.id, !s.is_shared, s.share_token),
      },
      {
        label: "Rename",
        icon: "fas fa-pen",
        action: () => {
          const chip = this.listEl?.querySelector(
            `[data-session-id="${s.id}"]`,
          ) as HTMLElement;
          if (chip) this.startRename(chip, s.id, s.title);
        },
      },
      {
        label: deleteWords().label,
        icon: "fas fa-trash",
        action: () => void this.deleteSessions([s.id]),
      },
    ];

    for (const item of items) {
      const el = document.createElement("div");
      el.className = "stx-shell-ai-context-menu-item";
      el.innerHTML = `<i class="${item.icon}"></i> ${item.label}`;
      el.addEventListener("click", (ev) => {
        ev.stopPropagation();
        this.dismissContextMenu();
        item.action();
      });
      menu.appendChild(el);
    }

    document.body.appendChild(menu);
    this.contextMenu = menu;
  }

  private dismissContextMenu(): void {
    if (this.contextMenu) {
      this.contextMenu.remove();
      this.contextMenu = null;
    }
  }

  private highlightActive(): void {
    if (!this.listEl) return;
    for (const el of this.listEl.querySelectorAll(
      ".stx-shell-ai-session-item",
    )) {
      const id = parseInt((el as HTMLElement).dataset.sessionId || "0", 10);
      el.classList.toggle("active", id === this.currentSessionId);
    }
  }

  private startRename(chip: HTMLElement, id: number, current: string): void {
    startSessionRename(chip, current, (title) =>
      fetch(`${API_URLS.llm.sessions}${id}/`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrf(),
        },
        body: JSON.stringify({ title }),
      }),
    );
  }

  /** Ask first, then delete the conversations. Files in the project stay. */
  private async deleteSessions(ids: number[]): Promise<void> {
    if (this.busy || ids.length === 0) return;
    const words = deleteWords();
    if (!window.confirm(ids.length > 1 ? words.many : words.one)) return;
    let failed = false;
    for (const id of ids) {
      if (!(await this.deleteOne(id))) failed = true;
      else if (this.currentSessionId === id) this.newChat();
    }
    this.selectedIds.clear();
    void this.loadSessions();
    if (failed) window.alert(words.failed);
  }

  /** Whether the conversation is gone (also when it was gone before). */
  private async deleteOne(id: number): Promise<boolean> {
    try {
      const resp = await fetch(`${API_URLS.llm.sessions}${id}/`, {
        method: "DELETE",
        headers: { "X-CSRFToken": getCsrf() },
      });
      return resp.ok || resp.status === 404;
    } catch (error) {
      console.error("[AI Chat] delete conversation:", error);
      return false;
    }
  }
}
