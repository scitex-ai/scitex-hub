/**
 * SSE Stream Handler for AI Chat
 * Processes Server-Sent Events from /apps/llm/api/chat/stream/
 */

import { escapeHtml } from "@/utils/escape-html";
import { clearWaiting, showWaiting } from "./waiting-note";
import {
  appendSubSteps,
  appendToolTags,
  markToolStatus,
  settleSubSteps,
  startToolClock,
  type SubStep,
  type ToolStep,
} from "./tool-tags";
import { dispatchStepDone } from "./step-events";
import { StoredMessage, saveMessage } from "./storage";
import { runUIActions, UIActionArgs } from "../ui-action/index";
import { renderMedia, MediaRef } from "./media-renderer";
import { type ChatErrorBody, renderErrorBody } from "./request-error";
import {
  renderMarkdown,
  highlightCodeBlocks,
  fixExternalLinks,
  guardLinks,
} from "./markdown-render";
import { appendReturnedFiles } from "./returned-files";
import { asCutOff, type CutOff } from "./cut-off-note";
import { showHint } from "./hint-note";
import { showMessagesLeft } from "./messages-left";
import { showUnavailable } from "./unavailable-note";
import {
  asContextUsage,
  type ContextUsage,
  showContextText,
  showContextUsage,
} from "./context-usage";
import {
  appendConfirmButton,
  appendOpenLink,
  appendRetryButton,
} from "./message-actions";

export interface StreamContext {
  messagesEl: HTMLElement;
  modelBadge: HTMLElement | null;
  historyScope: string;
  speak: (text: string) => void;
  autoSpeak: boolean;
  scrollIfNeeded?: () => void;
  /** The message this answer is for, sent again by a Retry button. */
  prompt?: string;
}

const RENDER_DEBOUNCE_MS = 150;

/** Flush accumulated text buffer as rendered markdown into a container */
function flushTextBuffer(
  textBuf: string,
  msgEl: HTMLElement,
): HTMLElement | null {
  if (!textBuf.trim()) return null;
  // Collapse 3+ consecutive newlines to max 2 (single paragraph break)
  const compacted = textBuf.replace(/\n{3,}/g, "\n\n");
  const wrapper = document.createElement("div");
  wrapper.className = "ai-md-segment";
  wrapper.innerHTML = renderMarkdown(compacted);
  highlightCodeBlocks(wrapper);
  fixExternalLinks(wrapper);
  msgEl.appendChild(wrapper);
  return wrapper;
}

/** An answer as the stream ended it. */
export interface StreamedAnswer {
  answer: string;
  succeeded: boolean;
  openUrl: string | null;
  steps: ToolStep[];
  contextUsage?: ContextUsage;
  /** The answer ended at the model's output limit: what the pane says so. */
  cutOff?: CutOff;
}

/** Process SSE stream and render assistant response */
export async function processStream(
  resp: Response,
  msgEl: HTMLElement,
  ctx: StreamContext,
): Promise<StreamedAnswer> {
  const toolsUsed: string[] = [];
  // Each step's tag as it ended, saved with the answer (opens after a reload).
  const toolSteps: ToolStep[] = [];
  const mediaRefs: MediaRef[] = [];
  let contextUser = "";
  let contextSlug = "";
  const reader = resp.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  // Text accumulator for markdown rendering
  let textBuf = "";
  let previewEl: HTMLElement | null = null;
  let renderTimer: ReturnType<typeof setTimeout> | null = null;

  /** Debounced live preview — show filtered rendered output only */
  function schedulePreview(): void {
    if (renderTimer) clearTimeout(renderTimer);
    renderTimer = setTimeout(() => {
      if (!textBuf.trim()) return;
      if (!previewEl) {
        previewEl = document.createElement("div");
        previewEl.className = "ai-md-segment ai-md-streaming";
        msgEl.appendChild(previewEl);
      }
      // Collapse excessive newlines and render as markdown
      const compacted = textBuf.replace(/\n{3,}/g, "\n\n");
      const html = renderMarkdown(compacted);
      // Strip empty <p></p> tags that create blank lines
      previewEl.innerHTML = html
        .replace(/<p>\s*<\/p>/g, "")
        .replace(/<br\s*\/?>\s*<br\s*\/?>/g, "");
      if (ctx.scrollIfNeeded) ctx.scrollIfNeeded();
      else
        requestAnimationFrame(() => {
          ctx.messagesEl.scrollTop = ctx.messagesEl.scrollHeight;
        });
    }, RENDER_DEBOUNCE_MS);
  }

  /** Finalize the current text segment: replace preview with final render */
  function finalizeTextSegment(): void {
    if (renderTimer) clearTimeout(renderTimer);
    renderTimer = null;
    if (previewEl) {
      previewEl.remove();
      previewEl = null;
    }
    flushTextBuffer(textBuf, msgEl);
    textBuf = "";
  }

  // Track raw text for storage
  let fullText = "";
  let failed = false;
  let completed = false;
  let hint: unknown;
  let pendingOpen: string | null = null;
  let contextUsage: ContextUsage | undefined;
  let cutOff: CutOff | undefined;
  const returnedUrls = new Set<string>();

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";

    for (const line of lines) {
      if (!line.startsWith("data: ")) continue;
      const raw = line.slice(6).trim();
      if (raw === "[DONE]") {
        completed = true;
        break;
      }
      let event: Record<string, unknown>;
      try {
        event = JSON.parse(raw);
      } catch {
        continue;
      }

      // A wait on the provider's per-minute limit shows one line until the
      // next event (rehearsal 4: no Retry button while it is waited out).
      if (event.type === "waiting") {
        showWaiting(msgEl, typeof event.text === "string" ? event.text : "");
        continue;
      }
      clearWaiting(msgEl);
      if (event.type === "chunk") {
        const chunk = event.text as string;
        textBuf += chunk;
        fullText += chunk;
        schedulePreview();
      } else if (event.type === "replace") {
        // The server takes the streamed words back: this text is the answer on
        // the screen, in the saved message and in the history of the next turn.
        msgEl.querySelectorAll(".ai-md-segment").forEach((el) => el.remove());
        previewEl = null;
        textBuf = fullText = event.text as string;
        schedulePreview();
      } else if (event.type === "tool_start") {
        // Flush text before tool tag
        finalizeTextSegment();
        toolsUsed.push(event.name as string);
        toolSteps.push({ name: event.name as string });
        appendToolTags(
          msgEl,
          [event.name as string],
          typeof event.summary === "string" ? event.summary : undefined,
        );
        startToolClock(msgEl, event.name as string);
        if (event.name === "audio_speak" && event.args) {
          try {
            const a = JSON.parse(event.args as string) as Record<
              string,
              unknown
            >;
            if (a.text) ctx.speak(a.text as string);
          } catch {
            /**/
          }
        }
        if (event.name === "ui_action" && event.args) {
          void runPageSteps(msgEl, event.args as string);
        }
      } else if (event.type === "tool_progress") {
        // What the running step does now, under its tag.
        if (Array.isArray(event.steps)) {
          appendSubSteps(msgEl, String(event.name), event.steps as SubStep[]);
        }
      } else if (event.type === "tool_end") {
        if (Array.isArray(event.urls)) {
          for (const url of event.urls) if (typeof url === "string") returnedUrls.add(url);
        }
        // How the step ended, and a link to its result page when it has one.
        if (typeof event.status === "string") {
          const ended = endedStep(event);
          markToolStatus(
            msgEl,
            ended.name,
            event.status,
            ended.duration_ms,
            ended.note,
            ended.image,
            ended.detail,
            ended.title,
          );
          const open = [...toolSteps]
            .reverse()
            .find((s) => s.name === ended.name && !s.status);
          if (open) Object.assign(open, ended);
        }
        // A composite operation's own sub-steps, under the step's tag.
        if (Array.isArray(event.steps)) {
          appendSubSteps(msgEl, String(event.name), event.steps as SubStep[]);
        } else {
          settleSubSteps(msgEl, String(event.name), String(event.status ?? ""));
        }
        const resultUrl = event.url;
        if (typeof resultUrl === "string" && resultUrl.startsWith("/apps/")) {
          finalizeTextSegment();
          appendOpenLink(msgEl, resultUrl, String(event.title || event.name));
        }
        // A finished app operation: let the app page beside the pane refresh.
        if (event.status === "ok" && typeof event.operation === "string") {
          dispatchStepDone({
            package: String(event.package ?? ""),
            operation: event.operation,
            project: String(event.project ?? ""),
            ...(typeof resultUrl === "string" && { url: resultUrl }),
          });
        }
      } else if (event.type === "confirm") {
        // A delete/overwrite the server did not run: the user decides.
        if (typeof event.token === "string") {
          finalizeTextSegment();
          appendConfirmButton(
            msgEl,
            event.token,
            String(event.name),
            typeof event.question === "string" ? event.question : undefined,
            typeof event.button === "string" ? event.button : undefined,
            typeof event.cancel === "string" ? event.cancel : undefined,
          );
        }
      } else if (event.type === "open") {
        // The assistant ran an app action that opens a page for the user.
        const url = event.url as string;
        if (typeof url === "string" && url.startsWith("/apps/")) {
          finalizeTextSegment();
          appendOpenLink(msgEl, url, String(event.label ?? "page"));
          pendingOpen = url;
        }
      } else if (event.type === "unavailable") {
        // Tools left out of this turn, and why: one line, once per change.
        showUnavailable(
          ctx.messagesEl,
          msgEl,
          typeof event.text === "string" ? event.text : "",
        );
      } else if (event.type === "allowance") {
        // The free messages left now: the line was written when the page opened.
        showMessagesLeft(event);
      } else if (event.type === "hint") {
        // Not a part of the answer: added under it, once it is complete.
        hint = event.text;
      } else if (event.type === "cut_off") {
        // Not a part of the answer: chat-mode.ts shows it under the bubble.
        cutOff = asCutOff(event);
      } else if (event.type === "context_usage") {
        // How much context the turn uses, measured by the server.
        contextUsage = asContextUsage(event) ?? contextUsage;
        if (contextUsage) showContextUsage(contextUsage);
      } else if (event.type === "context_text") {
        // The text itself, for the user to read; kept in this page only.
        showContextText(event.sections);
      } else if (event.type === "context") {
        contextUser = event.username as string;
        contextSlug = event.slug as string;
      } else if (event.type === "file_ops") {
        const ops = event.ops as { path: string; op: string }[];
        if (ops?.length) {
          for (const op of ops) {
            const badge = document.createElement("span");
            badge.className = `stx-shell-ai-file-op stx-shell-ai-file-op--${op.op}`;
            const icon =
              op.op === "created"
                ? "fa-plus-circle"
                : op.op === "modified"
                  ? "fa-pen"
                  : op.op === "moved"
                    ? "fa-arrow-right"
                    : "fa-trash";
            const parts = op.path.split("/");
            const fname = parts.pop() || op.path;
            const dir = parts.length > 0 ? parts.join("/") + "/" : "";
            badge.innerHTML = dir
              ? `<i class="fas ${icon}"></i> <span class="stx-shell-ai-file-op-dir">${escapeHtml(dir)}</span>${escapeHtml(fname)}`
              : `<i class="fas ${icon}"></i> ${escapeHtml(fname)}`;
            msgEl.appendChild(badge);
          }
          if (ctx.scrollIfNeeded) ctx.scrollIfNeeded();
        }
      } else if (event.type === "tool_result") {
        const media = event.media as MediaRef[] | undefined;
        if (media?.length && contextUser && contextSlug) {
          for (const ref of media) {
            mediaRefs.push(ref);
            msgEl.appendChild(renderMedia(ref, contextUser, contextSlug));
          }
          if (ctx.scrollIfNeeded) ctx.scrollIfNeeded();
          else
            requestAnimationFrame(() => {
              ctx.messagesEl.scrollTop = ctx.messagesEl.scrollHeight;
            });
        }
      } else if (event.type === "error") {
        failed = true;
        finalizeTextSegment();
        // The steps that ran, and what they said, stay on the screen.
        if (toolsUsed.length === 0 && !fullText) msgEl.remove();
        const errEl = document.createElement("div");
        errEl.className = "stx-shell-ai-msg error";
        ctx.messagesEl.appendChild(errEl);
        renderErrorBody(
          errEl,
          event as ChatErrorBody,
          `AI request failed: ${event.error as string}`,
        );
        saveMessage({ role: "error", text: errEl.textContent ?? "" });
        // The server's sentence is in the user's language; so is the label.
        if (event.retry && ctx.prompt && typeof event.retry_label === "string") {
          appendRetryButton(errEl, ctx.prompt, event.retry_label);
        }
      }
    }
  }

  // Flush any remaining text
  finalizeTextSegment();
  // Links to hosts no step returned are made-up: keep app paths, drop the rest.
  if (guardLinks(msgEl, returnedUrls)) fixExternalLinks(msgEl);
  // Files the steps made (a PDF) are linked under the answer when the answer
  // text itself does not link them (rehearsal 6: 「記事の PDF」 was not a link).
  appendReturnedFiles(msgEl, returnedUrls);
  if (!failed) showHint(msgEl, hint);

  // Refresh file tree if AI wrote files
  const fileTools = [
    "project_write_file",
    "project_exec_python",
    "project_exec_shell",
  ];
  if (
    toolsUsed.some((t) => fileTools.includes(t)) &&
    window.workspaceFilesTree
  ) {
    setTimeout(() => {
      window.workspaceFilesTree?.refresh();
      const treeEl = document.getElementById("file-tree");
      if (treeEl) {
        treeEl.classList.remove("wft-ai-refresh-flash");
        void treeEl.offsetWidth;
        treeEl.classList.add("wft-ai-refresh-flash");
      }
    }, 300);
  }

  // Save and optionally speak
  if (fullText || toolsUsed.length > 0 || mediaRefs.length > 0) {
    saveMessage({
      role: "assistant",
      text: fullText,
      toolsUsed: toolSteps,
      historyScope: completed && !failed ? ctx.historyScope : undefined,
      media: mediaRefs.length > 0 ? mediaRefs : undefined,
      contextUsage,
    } as StoredMessage);
    if (fullText && ctx.autoSpeak && !toolsUsed.includes("audio_speak"))
      ctx.speak(fullText);
  }
  if (cutOff) saveMessage({ role: "note", text: cutOff.text });
  // The answer as written (markdown), so a reopened conversation renders it
  // the same; the bubble's text content would lose its line breaks.
  return {
    answer: fullText,
    succeeded: completed && !failed,
    openUrl: pendingOpen,
    steps: toolSteps,
    contextUsage,
    cutOff,
  };
}

/** Run the AI's steps on this page; their tag says whether all of them ran. */
async function runPageSteps(msgEl: HTMLElement, args: string): Promise<void> {
  let steps: UIActionArgs;
  try {
    steps = JSON.parse(args) as UIActionArgs;
  } catch {
    markToolStatus(msgEl, "ui_action", "failed");
    return;
  }
  const all = await runUIActions(steps, "ai");
  markToolStatus(msgEl, "ui_action", all ? "ok" : "skipped");
}

/** A ``tool_end`` event as the tag it ends (``ToolStep``). */
function endedStep(event: Record<string, unknown>): ToolStep {
  const text = (v: unknown): string | undefined =>
    typeof v === "string" && v ? v : undefined;
  return {
    name: String(event.name),
    status: String(event.status),
    duration_ms:
      typeof event.duration_ms === "number" ? event.duration_ms : undefined,
    note: text(event.note),
    image: text(event.image),
    detail: text(event.detail),
    title: text(event.title),
  };
}
