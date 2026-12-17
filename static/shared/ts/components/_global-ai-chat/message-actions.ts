/**
 * Small actions under an assistant answer: copy it, and open a page the
 * assistant opened for the user (e.g. Live Paper after a Writer compile).
 */

import {
  inEmbeddedFrame,
  isFileLink,
  linkLabel,
  sameSiteTarget,
} from "./markdown-render";
import { postParentNavigation } from "../_site-dock/embed-navigation";

/** Copy text; falls back to a selection copy where the Clipboard API is refused. */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    let copied = false;
    try {
      copied = document.execCommand("copy");
    } catch {
      copied = false;
    }
    area.remove();
    return copied;
  }
}

/** The page's UI language ("ja", "en", ...), as Django rendered `<html lang>`. */
export function pageLanguage(doc: Document = document): string {
  return (doc.documentElement.lang || "en").toLowerCase().split("-")[0];
}

const COPY_WORDS: Record<
  string,
  { label: string; title: string; copied: string; fallback: string }
> = {
  en: {
    label: "Copy",
    title: "Copy this answer",
    copied: "Copied",
    fallback: "Select the text to copy",
  },
  ja: {
    label: "コピー",
    title: "この回答をコピー",
    copied: "コピーしました",
    fallback: "テキストを選択してコピーしてください",
  },
};

/** A "Copy" button under one answer; copies the answer as written. */
export function appendCopyButton(msgEl: HTMLElement, text: string): void {
  if (!text.trim() || msgEl.querySelector(":scope > .stx-shell-ai-msg-copy")) return;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "stx-shell-ai-msg-copy";
  button.dataset.copyAnswer = "";
  const words = COPY_WORDS[pageLanguage()] ?? COPY_WORDS.en;
  const label = words.label;
  button.textContent = label;
  button.title = words.title;
  button.addEventListener("click", async () => {
    const copied = await copyText(text);
    button.textContent = copied ? words.copied : words.fallback;
    setTimeout(() => {
      button.textContent = label;
    }, 1600);
  });
  msgEl.appendChild(button);
}

/** Open an app page for the user: the page beside the panel, or this tab. */
export function openForUser(url: string): void {
  if (window.parent !== window && postParentNavigation(url)) return;
  window.location.assign(url);
}

/**
 * The event a Confirm or Retry button sends up to the chat (chat-mode.ts):
 * the message to send next, and for Confirm the token of the stored call.
 */
export const RESEND_EVENT = "stx-ai-resend";

export interface ResendDetail {
  prompt: string;
  confirmToken?: string;
}

function resend(button: HTMLButtonElement, detail: ResendDetail): void {
  button.disabled = true;
  button.dispatchEvent(
    new CustomEvent<ResendDetail>(RESEND_EVENT, { detail, bubbles: true }),
  );
}

/**
 * A Retry button under a failed answer (the server's ``retry_label``, in the
 * user's language): sends the same message again.
 */
export function appendRetryButton(
  errEl: HTMLElement,
  prompt: string,
  label: string,
): void {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "stx-shell-ai-error-retry";
  button.dataset.retry = "";
  button.textContent = label;
  button.addEventListener("click", () => resend(button, { prompt }));
  errEl.append(" ", button);
}

/**
 * A Confirm button for an action that deletes or overwrites data. The server
 * did not run it; clicking sends the next message with the call's token, and
 * the server runs exactly that call, once.
 */
export function appendConfirmButton(
  msgEl: HTMLElement,
  token: string,
  label: string,
  question?: string,
  buttonText?: string,
): void {
  const box = document.createElement("div");
  box.className = "stx-shell-ai-msg-confirm";
  const text = document.createElement("span");
  // The server's sentence (the user's language, and why it asks) when given.
  text.textContent = question || `"${label}" deletes or overwrites data. Run it?`;
  const button = document.createElement("button");
  button.type = "button";
  button.dataset.confirmToken = token;
  button.textContent = buttonText || `Confirm: ${label}`;
  button.addEventListener("click", () =>
    resend(button, { prompt: buttonText || `Confirm: ${label}`, confirmToken: token }),
  );
  box.append(text, button);
  msgEl.appendChild(box);
}

/** Call ``handler`` when a Confirm or Retry button inside ``container`` is clicked. */
export function onResend(
  container: HTMLElement | null,
  handler: (detail: ResendDetail) => void,
): void {
  container?.addEventListener(RESEND_EVENT, (event) => {
    handler((event as CustomEvent<ResendDetail>).detail);
  });
}

/**
 * A link to what a step made or the page the assistant opened, kept in the
 * answer: named by the step (and the file's name), opened outside the panel.
 */
export function appendOpenLink(msgEl: HTMLElement, url: string, label: string): void {
  const link = document.createElement("a");
  link.className = "stx-shell-ai-msg-open";
  link.href = url;
  link.textContent = isFileLink(url) ? `${label}（${linkLabel(url)}）↗` : `${label} ↗`;
  link.title = url;
  const target = sameSiteTarget(url, inEmbeddedFrame());
  if (target) {
    link.target = target;
    link.rel = "noopener";
  }
  msgEl.appendChild(link);
}
