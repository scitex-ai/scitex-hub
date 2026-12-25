/** AI Panel Chat Mode — send, stream, bash exec, sessions, voice. */

import { collectPageHints, readActiveProjectSlug } from "./context";
import {
  type StoredMedia,
  type StoredRole,
  fillStoredMessage,
} from "./stored-message";
import { VoiceRecorder } from "./recorder";
import { describeChatMic, toggleChatMic } from "./mic-toggle";
import { speakText } from "./speech";
import { clearMessages, loadMessages, saveMessage } from "./storage";
import { processStream } from "./stream-handler";
import { runBashInto } from "./bash-exec";
import { loadHistory, pushHistory } from "./history";
import { getCsrfToken } from "../../utils/csrf";
import type { SessionMessage } from "./session-types";
import type { SessionsPanel } from "./sessions-panel";
import type { ImageInputManager } from "./image-input";
import { initImageCapture } from "./image-capture";
import { refreshChatDestination, setChatRequestState } from "./model-badge";
import { showWorking } from "./working-sign";
import {
  appendCopyButton,
  DECLINED_EVENT,
  type DeclinedDetail,
  onResend,
  openForUser,
} from "./message-actions";
import { copyTranscript, printTranscript } from "./chat-transcript";
import { type ChatTurn, postChatTurn, turnBytes, withPageContext } from "./chat-request";
import { renderRequestError } from "./request-error";
import {
  collectHistory,
  embedPagePath,
  embedConversationTitle,
  followBottom,
  keepAtBottom,
  notifyParentSent,
  scrollToStart,
} from "./embed-conversation";
import { changeNote, clearanceNow, isWithheld } from "./change-note";
import { clearAttachments, composeMessage, hasUnresolvedUploads } from "./attachments";
import { drawPendingConfirmations } from "./pending-confirmations";
import { removeContinueButtons, showCutOff } from "./cut-off-note";
import { keepAnswer } from "./keep-answer";
import { restoreContextUsage, showContextUsage } from "./context-usage";

import type { AiContext, ChatModeRefs } from "./chat-mode-types";

// Re-exported: callers and tests import these from chat-mode.
export type { ChatModeRefs } from "./chat-mode-types";
export { contextChangedText, modelSwitchedText } from "./change-note";
export { drawPendingConfirmations } from "./pending-confirmations";

export class AIPanelChatMode {
  private messagesEl: HTMLElement | null = null;
  private inputEl: HTMLTextAreaElement | null = null;
  private sendBtn: HTMLButtonElement | null = null;
  private speakBtn: HTMLButtonElement | null = null;
  private micBtn: HTMLButtonElement | null = null;
  private sttModelSelect: HTMLSelectElement | null = null;
  private modelBadge: HTMLElement | null = null;

  private busy = false;
  /** The model/project scope a change note was last shown for. */
  private notedScope: string | null = null;
  /** Sent once with the next message: the user confirmed that step. */
  private pendingConfirmToken: string | null = null;
  private autoSpeak = false;
  private currentAudio: HTMLAudioElement | null = null;
  private recorder: VoiceRecorder | null = null;
  private imageInput: ImageInputManager | null = null;

  // C-p / C-n history (readline-style)
  private history: string[] = [];
  private historyIdx = -1;
  private historyDraft = "";

  // Shared context reference (mutated externally)
  private context: AiContext = {};

  // Sessions panel reference (set externally)
  private sessionsPanel: SessionsPanel | null = null;

  // Auto-scroll: true when user is at/near bottom, false when scrolled up
  private _userAtBottom = true;

  init(refs: ChatModeRefs, context: AiContext, autoSpeak: boolean): void {
    this.messagesEl = refs.messagesEl;
    this.inputEl = refs.inputEl;
    this.sendBtn = refs.sendBtn;
    this.speakBtn = refs.speakBtn;
    this.micBtn = refs.micBtn;
    this.sttModelSelect = refs.sttModelSelect;
    this.modelBadge = refs.modelBadge;
    this.context = context;
    this.autoSpeak = autoSpeak;
    this.recorder = new VoiceRecorder(refs.volBars, this.micBtn);
    describeChatMic(this.micBtn);
    this.history = loadHistory();

    // Image, webcam, and sketch support
    this.imageInput = initImageCapture(refs);

    // A Confirm button under an answer is sent as the next message.
    onResend(this.messagesEl, ({ prompt, confirmToken }) => {
      if (this.busy || !this.inputEl) return;
      this.pendingConfirmToken = confirmToken ?? null;
      this.inputEl.value = prompt;
      void this.send();
    });

    // A confirm card's Cancel: the line stays in the conversation (the card
    // itself is not redrawn after a reload once its call is declined).
    this.messagesEl?.addEventListener(DECLINED_EVENT, (event) => {
      const { text } = (event as CustomEvent<DeclinedDetail>).detail;
      saveMessage({ role: "note", text });
      void this.sessionsPanel?.saveMessage("note", text);
    });

    // Auto-scroll on new content only while the user is at the bottom.
    followBottom(
      this.messagesEl,
      () => this._userAtBottom,
      (atBottom) => {
        this._userAtBottom = atBottom;
      },
    );
  }

  /** Scroll to bottom — always scroll during active chat */
  scrollToBottomIfNeeded(): void {
    if (!this.messagesEl) return;
    this.messagesEl.scrollTop = 999999;
  }

  /** Force scroll to bottom (e.g. on restore, user sends message) */
  scrollToBottom(): void {
    if (!this.messagesEl) return;
    this._userAtBottom = true;
    this.messagesEl.scrollTop = 999999;
  }

  setContext(context: AiContext): void {
    this.context = context;
  }

  setSessionsPanel(sp: SessionsPanel): void {
    this.sessionsPanel = sp;
  }

  /** An answer is running: nothing else is sent, no conversation goes away. */
  private setBusy(busy: boolean): void {
    this.busy = busy;
    if (this.sendBtn) this.sendBtn.disabled = busy;
    this.sessionsPanel?.setBusy(busy);
  }

  private resetConversationAttachments(): void {
    clearAttachments();
    this.imageInput?.clearAttachments();
  }

  /** Load messages from a session into the chat area */
  loadSessionMessages(messages: SessionMessage[], _sessionId: number): void {
    if (!this.messagesEl) return;
    this.resetConversationAttachments();
    this.messagesEl.innerHTML = "";
    let last: HTMLElement | null = null;
    for (const msg of messages) {
      const el = this.renderStored(
        msg.role,
        msg.text,
        msg.tools_used,
        msg.media,
        msg.history_scope,
      );
      if (msg.role === "assistant") last = el;
    }
    restoreContextUsage(messages);
    // A call that still waits for Confirm keeps its card across a reload.
    const pending = drawPendingConfirmations(this.messagesEl, last);
    if (pending) last = pending;
    // The agent panel reopens on the start of its newest answer.
    if (last && embedPagePath(window.location.search)) {
      this.showAnswerStart(last);
      return;
    }
    this.scrollToBottom();
    keepAtBottom(this.messagesEl);
  }

  /** Clear chat and show empty state */
  clearChat(): void {
    this.clearConversation();
  }

  /** Copy all chat messages as plain text to clipboard */
  async copyChat(): Promise<void> {
    if (this.messagesEl) await copyTranscript(this.messagesEl);
  }

  /** Print the chat conversation via browser print dialog */
  printChat(): void {
    if (this.messagesEl) printTranscript();
  }

  /* ── Conversation ──────────────────────────────────────────── */

  clearConversation(): void {
    this.resetConversationAttachments();
    this.pendingConfirmToken = null;
    clearMessages();
    showContextUsage(null);
    if (this.messagesEl) {
      this.messagesEl.innerHTML = `
        <div class="stx-shell-ai-empty">
          <img src="/static/shared/images/scitex_logos/scitex-icons/scitex-icon-snake-only.svg" alt="SciTeX" class="stx-empty-avatar" />
          <span>Ask anything about Scientific Research.</span>
          <span>I can take actions: stats, plots, literature, and your current work.</span>
        </div>`;
    }
  }

  restoreConversation(): void {
    // The agent panel shows the page's own conversation (sessions-panel.ts),
    // never the browser-wide message store of the full chat.
    if (embedPagePath(window.location.search)) return;
    const stored = loadMessages();
    if (stored.length === 0 || !this.messagesEl) return;
    this.messagesEl.innerHTML = "";
    for (const msg of stored)
      this.renderStored(
        msg.role,
        msg.text,
        msg.toolsUsed,
        msg.media,
        msg.historyScope,
      );
    restoreContextUsage(stored);
    this.scrollToBottom();
    keepAtBottom(this.messagesEl);
  }

  /** One saved message, rendered as it was shown. */
  private renderStored(
    role: StoredRole,
    text: string,
    tools?: Parameters<typeof fillStoredMessage>[3],
    media?: StoredMedia,
    historyScope?: string,
  ): HTMLElement {
    const message = fillStoredMessage(
      this.createMsgEl(role),
      role,
      text,
      tools,
      media,
    );
    if (historyScope) message.dataset.historyScope = historyScope;
    if (role === "assistant") appendCopyButton(message, text);
    return message;
  }

  /**
   * Show the newest answer from its start: a long answer is read from the
   * top, not from its last line. A short one is shown whole, at the bottom.
   */
  showAnswerStart(msgEl: HTMLElement): void {
    const el = this.messagesEl;
    if (!el) return;
    const show = () => {
      if (msgEl.offsetHeight > el.clientHeight * 0.6) {
        this._userAtBottom = false;
        scrollToStart(el, msgEl);
      } else {
        this.scrollToBottom();
      }
    };
    show();
    // Again once the panel has finished growing and fonts/images settled.
    setTimeout(show, 350);
  }

  createMsgEl(role: "user" | "assistant" | "error" | "note"): HTMLElement {
    const el = document.createElement("div");
    el.className = `stx-shell-ai-msg ${role}`;
    this.messagesEl?.appendChild(el);
    this.scrollToBottomIfNeeded();
    return el;
  }

  /* ── History Navigation ────────────────────────────────────── */

  navigateHistory(delta: -1 | 1): void {
    if (!this.inputEl || this.history.length === 0) return;
    if (this.historyIdx === -1) this.historyDraft = this.inputEl.value;
    const next = this.historyIdx + delta;
    if (next < -1 || next >= this.history.length) return;
    this.historyIdx = next;
    this.inputEl.value = next === -1 ? this.historyDraft : this.history[next];
    this.inputEl.dispatchEvent(new Event("input"));
    const len = this.inputEl.value.length;
    this.inputEl.setSelectionRange(len, len);
  }

  /* ── Page Hints ────────────────────────────────────────────── */

  collectPageHints(): string[] {
    return collectPageHints();
  }

  /* ── Send / Stream ─────────────────────────────────────────── */

  async send(): Promise<void> {
    if (this.busy || !this.inputEl || !this.messagesEl || hasUnresolvedUploads()) return;
    const { prompt, modelPrompt } = composeMessage(this.inputEl.value.trim());
    if (!prompt) return;

    this.history = pushHistory(this.history, prompt);
    this.historyIdx = -1;

    if (prompt.startsWith("!")) {
      await this.execBash(prompt.slice(1).trim());
      return;
    }

    // Chat commands
    if (prompt === "/clear") {
      this.clearChat();
      this.inputEl.value = "";
      return;
    }

    const destinationId = this.modelBadge?.dataset.destinationId;
    if (!destinationId) {
      setChatRequestState(this.modelBadge, "blocked");
      if (await refreshChatDestination(this.modelBadge)) {
        this.createMsgEl("error").textContent =
          "Review the AI destination before sending your message.";
      }
      return;
    }

    this.currentAudio?.pause();
    this.currentAudio = null;
    this.messagesEl.querySelector(".stx-shell-ai-empty")?.remove();
    const project = readActiveProjectSlug();
    // Kept with each message: its AI, its project and the AI's clearance now.
    const historyScope = JSON.stringify([
      destinationId,
      project,
      clearanceNow(destinationId),
    ]);
    const history = collectHistory(this.messagesEl, historyScope);
    const { modelSwitched, text: noteText } = changeNote(
      this.messagesEl,
      destinationId,
      project,
      history.length,
      this.notedScope,
      isWithheld(history, destinationId),
    );
    withPageContext(this.context, project, this.collectPageHints());
    const turn: ChatTurn = {
      prompt: modelPrompt,
      destinationId,
      context: this.context,
      history,
      images: [],
      modelSwitched,
    };
    if (this.imageInput?.hasAttachments()) {
      this.setBusy(true);
      this.inputEl.readOnly = true; // what is typed now would be cleared
      const images = await this.imageInput.fitInto(turnBytes(turn));
      this.inputEl.readOnly = false;
      this.setBusy(false);
      if (!images) {
        // The pane says why; the draft stays. A confirmation is not kept.
        this.pendingConfirmToken = null;
        return;
      }
      turn.images = images;
    }
    if (noteText) {
      // A neutral line (not an error) in the user's language, once per change.
      const notice = this.createMsgEl("note");
      notice.setAttribute("role", "status");
      notice.textContent = noteText;
      this.notedScope = JSON.stringify([destinationId, project]);
      saveMessage({ role: "note", text: noteText });
      void this.sessionsPanel?.saveMessage("note", noteText);
    }
    // User is actively chatting — always scroll to bottom
    this._userAtBottom = true;
    // A "Continue" belongs to the newest answer only.
    removeContinueButtons(this.messagesEl);
    const userEl = this.createMsgEl("user");
    userEl.textContent = prompt;
    // The agent panel grows so the answer is visible (phone sheet).
    notifyParentSent();
    // Show inline thumbnails in the user message if images attached
    this.imageInput?.renderInlineThumbsInto(userEl);

    this.imageInput?.clearAttachments();

    this.inputEl.value = "";
    this.inputEl.style.height = "auto";

    // From here on a new chat or a delete would lose the answer.
    this.setBusy(true);

    // Auto-create session if none active. In the agent panel it is the
    // project's one conversation, named after the project (else the page).
    if (this.sessionsPanel && !this.sessionsPanel.currentSessionId) {
      const title =
        embedConversationTitle(window.location.search) ??
        (prompt.length > 50 ? prompt.slice(0, 47) + "..." : prompt);
      await this.sessionsPanel.createSession(title);
    }

    const working = showWorking(this.messagesEl);

    setChatRequestState(this.modelBadge, "sending");
    const confirmToken = this.pendingConfirmToken ?? undefined;
    this.pendingConfirmToken = null;
    try {
      clearAttachments();
      const resp = await postChatTurn({ ...turn, confirmToken });

      if (!resp.ok || !resp.body) {
        setChatRequestState(this.modelBadge, "failed");
        working.remove();
        const errEl = this.createMsgEl("error");
        await renderRequestError(errEl, resp);
        if (resp.status === 409 || resp.status === 503) {
          if (this.inputEl && !this.inputEl.value) this.inputEl.value = prompt;
          await refreshChatDestination(this.modelBadge);
        }
        saveMessage({ role: "error", text: errEl.textContent ?? "" });
        return;
      }

      const msgEl = this.createMsgEl("assistant");
      working.keepLast();
      saveMessage({ role: "user", text: prompt, historyScope });
      void this.sessionsPanel?.saveMessage(
        "user",
        prompt,
        undefined,
        undefined,
        historyScope,
      );
      document.getElementById("pane-chat")?.classList.add("ai-streaming");
      const ended = await processStream(resp, msgEl, {
        messagesEl: this.messagesEl,
        modelBadge: this.modelBadge,
        historyScope,
        speak: (t) => void this.speak(t),
        autoSpeak: this.autoSpeak,
        scrollIfNeeded: () => {
          working.keepLast();
          this.scrollToBottomIfNeeded();
        },
        prompt,
      });
      working.remove();
      const { succeeded } = ended;
      if (succeeded) {
        userEl.dataset.historyScope = historyScope;
        msgEl.dataset.historyScope = historyScope;
      }
      setChatRequestState(this.modelBadge, succeeded ? "succeeded" : "failed");
      const kept = keepAnswer(msgEl, ended, historyScope, this.sessionsPanel);
      this.showAnswerStart(msgEl);
      if (ended.cutOff) {
        await kept;
        showCutOff(this.createMsgEl("note"), ended.cutOff);
        this.showAnswerStart(msgEl);
      }
      // Once the answer is saved: the page the assistant opened (Live Paper…).
      if (succeeded && ended.openUrl) {
        await kept;
        openForUser(ended.openUrl, this.sessionsPanel?.getSessionId() ?? null);
      }
    } catch (err) {
      setChatRequestState(this.modelBadge, "failed");
      working.remove();
      const errEl = this.createMsgEl("error");
      errEl.textContent = `Network error: ${err}`;
      saveMessage({ role: "error", text: errEl.textContent });
    } finally {
      working.remove();
      document.getElementById("pane-chat")?.classList.remove("ai-streaming");
      this.setBusy(false);
      this.inputEl?.focus();
    }
  }

  async execBash(command: string): Promise<void> {
    if (!this.messagesEl) return;
    this.messagesEl.querySelector(".stx-shell-ai-empty")?.remove();
    const userEl = this.createMsgEl("user");
    userEl.textContent = `! ${command}`;
    saveMessage({ role: "user", text: `! ${command}` });
    this.inputEl!.value = "";
    this.inputEl!.style.height = "auto";
    this.setBusy(true);
    try {
      const text = await runBashInto(
        command,
        readActiveProjectSlug(),
        getCsrfToken(),
        (role) => this.createMsgEl(role),
      );
      if (text !== null) saveMessage({ role: "assistant", text });
    } finally {
      this.setBusy(false);
      this.inputEl?.focus();
    }
  }

  /* ── Speak ─────────────────────────────────────────────────── */

  async speak(text: string): Promise<void> {
    this.currentAudio?.pause();
    this.currentAudio = null;
    this.currentAudio = await speakText(text, getCsrfToken());
  }

  toggleSpeak(): void {
    this.autoSpeak = !this.autoSpeak;
    this.speakBtn?.classList.toggle("active", this.autoSpeak);
    if (!this.autoSpeak) {
      this.currentAudio?.pause();
      this.currentAudio = null;
      window.speechSynthesis?.cancel();
    }
  }

  get isAutoSpeak(): boolean {
    return this.autoSpeak;
  }

  /* ── Mic / Recording ───────────────────────────────────────── */

  toggleRecording(): void {
    toggleChatMic(
      this.recorder,
      this.inputEl,
      this.micBtn,
      () => this.sttModelSelect?.value ?? "",
    );
  }
}
