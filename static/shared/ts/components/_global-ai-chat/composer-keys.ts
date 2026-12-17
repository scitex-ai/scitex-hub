/**
 * The chat composer's keys and attachments.
 *
 * - Alt+A (the hub's AI-chat chord) puts the cursor in the message box; in
 *   the agent panel, pressed again from the box, it collapses the panel.
 * - Ctrl+U / Cmd+U (hub command file:upload) opens a file picker; so do the
 *   attach buttons ([data-ai-attach]). Files go through the pane's existing
 *   upload API (utils/file-upload.ts, /apps/llm/api/upload/, the same as a
 *   drag-and-drop), and their saved paths are added to the message.
 * - The message box grows with its text up to a share of the window.
 */

import { uploadFiles } from "../../utils/file-upload";
import { runHubCommand, setFileUploadHandler } from "../keyboard-shortcuts";
import {
  EMBED_COLLAPSE_MESSAGE,
  EMBED_FOCUS_MESSAGE,
} from "../_site-dock/chat-float";
import { isFocusChord } from "../_site-dock/agent-panel-keys";

/** The message box grows up to this share of the window height. */
export const MAX_COMPOSER_SHARE = 0.4;

/** The message box the user sees: the welcome box before the first message. */
export function visibleComposer(doc: Document = document): HTMLTextAreaElement | null {
  const welcome = doc.querySelector<HTMLElement>(".ws-chat-pane");
  const welcomeInput = doc.getElementById("chat-welcome-input");
  if (
    welcome &&
    !welcome.classList.contains("has-messages") &&
    welcomeInput instanceof HTMLTextAreaElement
  ) {
    return welcomeInput;
  }
  const input = doc.getElementById("stx-shell-ai-input");
  return input instanceof HTMLTextAreaElement ? input : null;
}

/** Put the cursor at the end of the visible message box. */
export function focusComposer(doc: Document = document): HTMLTextAreaElement | null {
  const input = visibleComposer(doc);
  if (!input) return null;
  input.focus();
  const end = input.value.length;
  input.setSelectionRange(end, end);
  return input;
}

/** Grow the message box with its text, up to MAX_COMPOSER_SHARE of the window. */
export function growComposer(input: HTMLTextAreaElement): void {
  input.style.height = "auto";
  const cap = Math.max(160, Math.round(window.innerHeight * MAX_COMPOSER_SHARE));
  input.style.height = `${Math.min(input.scrollHeight, cap)}px`;
}

/** Add saved file paths to a message box, after what is typed there. */
export function addAttachedPaths(paths: string[], input: HTMLTextAreaElement): void {
  const label =
    paths.length === 1
      ? `Uploaded file: ${paths[0]}`
      : `Uploaded files:\n${paths.map((p) => `  ${p}`).join("\n")}`;
  const existing = input.value.trim();
  input.value = existing ? `${existing}\n${label}` : label;
  input.focus();
  growComposer(input);
}

function pickerInput(doc: Document): HTMLInputElement {
  const existing = doc.getElementById("stx-shell-ai-attach-file");
  if (existing instanceof HTMLInputElement) return existing;
  const input = doc.createElement("input");
  input.type = "file";
  input.multiple = true;
  input.hidden = true;
  input.id = "stx-shell-ai-attach-file";
  input.addEventListener("change", () => {
    const files = input.files;
    if (files && files.length > 0) void attachFiles(files);
    input.value = "";
  });
  doc.body.appendChild(input);
  return input;
}

/** Upload files and add their saved paths to the visible message box. */
export async function attachFiles(
  files: FileList,
  upload: (files: FileList) => Promise<string[]> = uploadFiles,
): Promise<string[]> {
  try {
    const paths = await upload(files);
    const input = visibleComposer();
    if (input && paths.length > 0) addAttachedPaths(paths, input);
    return paths;
  } catch (err) {
    console.error("[AI Chat] File upload error:", err);
    return [];
  }
}

/** Open the file picker of the chat composer. */
export function openAttachPicker(doc: Document = document): void {
  pickerInput(doc).click();
}

function inEmbeddedPanel(): boolean {
  return (
    window.parent !== window &&
    new URLSearchParams(window.location.search).get("embed") === "1"
  );
}

function bindEmbeddedFocus(): void {
  window.addEventListener("message", (event) => {
    if (
      event.origin !== window.location.origin ||
      event.source !== window.parent ||
      (event.data as { type?: unknown } | null)?.type !== EMBED_FOCUS_MESSAGE
    ) {
      return;
    }
    focusComposer();
  });
}

function onKeydown(e: KeyboardEvent): void {
  if (isFocusChord(e)) {
    // Inside the agent panel the composer owns Alt+A; elsewhere the hub's
    // ai-panel:toggle keeps it.
    if (!inEmbeddedPanel()) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    const input = visibleComposer();
    if (input && document.activeElement === input) {
      window.parent.postMessage(
        { type: EMBED_COLLAPSE_MESSAGE },
        window.location.origin,
      );
    } else {
      focusComposer();
    }
    return;
  }
  // Cmd+U on a Mac: the same file:upload command as Ctrl+U.
  if (
    e.metaKey &&
    !e.ctrlKey &&
    !e.altKey &&
    !e.shiftKey &&
    e.key.toLowerCase() === "u" &&
    runHubCommand("file:upload", "keyboard")
  ) {
    e.preventDefault();
  }
}

/** Wire the composer's keys, attach buttons and auto-grow. */
export function initComposerKeys(doc: Document = document): void {
  setFileUploadHandler(() => openAttachPicker(doc));
  doc.addEventListener("keydown", onKeydown, true);
  if (inEmbeddedPanel()) bindEmbeddedFocus();
  doc.addEventListener("click", (e) => {
    const button = (e.target as Element | null)?.closest?.("[data-ai-attach]");
    if (!button) return;
    e.preventDefault();
    openAttachPicker(doc);
  });
  const input = doc.getElementById("stx-shell-ai-input");
  if (input instanceof HTMLTextAreaElement) {
    input.addEventListener("input", () => growComposer(input));
  }
}
