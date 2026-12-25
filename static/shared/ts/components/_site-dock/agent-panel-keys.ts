/**
 * Agent panel — Alt+A puts the cursor in the assistant's message box.
 *
 * Alt+A is the hub's existing "AI chat" chord (keyboard-shortcuts.ts,
 * ai-panel:toggle). "/" and Ctrl/Cmd+K are taken by the header search. On a
 * page with the agent panel: Alt+A opens the panel and focuses its message
 * box; pressed again from inside the panel, it collapses the panel.
 */

import { EMBED_COLLAPSE_MESSAGE, EMBED_FOCUS_MESSAGE } from "./chat-float";

/** The label shown in hints and tooltips. */
export const FOCUS_CHORD_LABEL = "Alt+A";

type ChordEvent = Pick<
  KeyboardEvent,
  "key" | "code" | "altKey" | "ctrlKey" | "metaKey" | "shiftKey"
>;

/** Alt+A (Option+A on a Mac, where the key itself types "å"). */
export function isFocusChord(e: ChordEvent): boolean {
  if (!e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return false;
  return e.code === "KeyA" || e.key.toLowerCase() === "a";
}

export interface FocusShortcutTarget {
  frame: HTMLIFrameElement;
  isOpen: () => boolean;
  open: () => void;
  collapse: () => void;
}

/** Ask the embedded chat to focus its message box (once it has loaded). */
function focusFrame(frame: HTMLIFrameElement): void {
  if (!frame.isConnected) return;
  frame.focus();
  frame.contentWindow?.postMessage(
    { type: EMBED_FOCUS_MESSAGE },
    window.location.origin,
  );
}

/** True once the conversation document in the frame has loaded. */
function frameReady(frame: HTMLIFrameElement): boolean {
  try {
    const doc = frame.contentDocument;
    return Boolean(
      frame.getAttribute("src") &&
        doc &&
        doc.readyState === "complete" &&
        doc.location.href !== "about:blank",
    );
  } catch {
    return false;
  }
}

export function bindFocusShortcut(target: FocusShortcutTarget): void {
  const { frame } = target;
  let focusOnLoad = false;
  frame.addEventListener("load", () => {
    if (!focusOnLoad) return;
    focusOnLoad = false;
    focusFrame(frame);
  });

  document.addEventListener("keydown", (e) => {
    if (!isFocusChord(e) || !frame.isConnected) return;
    // A page with the hub's own AI panel keeps Alt+A for that panel.
    if (document.getElementById("stx-shell-ai-panel")) return;
    e.preventDefault();
    if (!target.isOpen()) target.open();
    // A conversation still loading takes the focus once it is ready.
    focusOnLoad = !frameReady(frame);
    focusFrame(frame);
  });

  // Alt+A pressed inside the panel: the embedded chat asks to collapse.
  window.addEventListener("message", (event) => {
    if (
      event.origin !== window.location.origin ||
      event.source !== frame.contentWindow ||
      (event.data as { type?: unknown } | null)?.type !== EMBED_COLLAPSE_MESSAGE
    ) {
      return;
    }
    target.collapse();
  });
}
