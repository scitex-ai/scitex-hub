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
import { carryConversation, embedConversationPlace } from "./embed-conversation";
import { PERSON_ONLY } from "../ui-action/target";
import { type DeclineResult, declineConfirmation } from "./chat-request";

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

export interface CopyWords {
  copy: string;
  copied: string;
  failed: string;
}

/**
 * The copy words in the user's language, from the i18n catalogue (rendered
 * into templates/chat/partials/assistant_status.html).
 */
export function copyWords(doc: Document = document): CopyWords {
  const el = doc.querySelector<HTMLElement>("[data-ai-copy-words]");
  return {
    copy: el?.dataset.copy || "Copy",
    copied: el?.dataset.copied || "Copied",
    failed: el?.dataset.copyFailed || "Select the text to copy",
  };
}

const COPY_ICON = "fas fa-copy";
const COPIED_ICON = "fas fa-check";

function setCopyState(button: HTMLButtonElement, icon: string, label: string): void {
  button.title = label;
  button.setAttribute("aria-label", label);
  const glyph = button.querySelector("i");
  if (glyph) glyph.className = icon;
}

/**
 * A copy icon in the answer's corner (shown on hover); copies the answer as
 * written. Right-click on the answer offers the same (message-context-menu.ts).
 */
export function appendCopyButton(msgEl: HTMLElement, text: string): void {
  if (!text.trim() || msgEl.querySelector(":scope > .stx-shell-ai-msg-copy")) return;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "stx-shell-ai-msg-copy";
  button.dataset.copyAnswer = "";
  button.appendChild(document.createElement("i")).setAttribute("aria-hidden", "true");
  const words = copyWords();
  setCopyState(button, COPY_ICON, words.copy);
  button.addEventListener("click", async () => {
    const copied = await copyText(text);
    setCopyState(button, copied ? COPIED_ICON : COPY_ICON, copied ? words.copied : words.failed);
    setTimeout(() => setCopyState(button, COPY_ICON, words.copy), 1600);
  });
  msgEl.prepend(button);
}

/**
 * Open an app page for the user: the page beside the panel, or this tab. The
 * conversation *sessionId* goes along to the page's project.
 */
export function openForUser(url: string, sessionId: number | null = null): void {
  if (embedConversationPlace(window.location.search) !== null) {
    carryConversation(window.localStorage, url, sessionId);
  }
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
 * The event a confirm card's Cancel sends up to the chat (chat-mode.ts) once
 * the server answered: the line to keep in the conversation.
 */
export const DECLINED_EVENT = "stx-ai-declined";

export interface DeclinedDetail {
  text: string;
  declined: boolean;
}

/**
 * Cancel on a confirm card: the server declines the stored call (nothing
 * runs), then the card says so and both its buttons stay disabled.
 */
async function cancelCard(box: HTMLElement, token: string): Promise<void> {
  const buttons = [...box.querySelectorAll<HTMLButtonElement>("button")];
  buttons.forEach((b) => (b.disabled = true));
  let result: DeclineResult;
  try {
    result = await declineConfirmation(token);
  } catch (err) {
    // Nothing was decided: the user may press either button again.
    buttons.forEach((b) => (b.disabled = false));
    showCardStatus(box, `Network error: ${err}`);
    return;
  }
  box.classList.add(result.declined ? "is-cancelled" : "is-stale");
  showCardStatus(box, result.text);
  box.dispatchEvent(
    new CustomEvent<DeclinedDetail>(DECLINED_EVENT, { detail: result, bubbles: true }),
  );
}

function showCardStatus(box: HTMLElement, text: string): void {
  let status = box.querySelector<HTMLElement>(".stx-shell-ai-msg-confirm-status");
  if (!status) {
    status = document.createElement("span");
    status.className = "stx-shell-ai-msg-confirm-status";
    status.setAttribute("role", "status");
    box.appendChild(status);
  }
  status.textContent = text;
}

/**
 * A Confirm button for an action that deletes or overwrites data, and a
 * Cancel beside it. The server did not run it; Confirm sends the next message
 * with the call's token, and the server runs exactly that call, once. Cancel
 * declines that call on the server (``cancelCard``); nothing runs.
 */
export function appendConfirmButton(
  msgEl: HTMLElement,
  token: string,
  label: string,
  question?: string,
  buttonText?: string,
  cancelText?: string,
): void {
  const box = document.createElement("div");
  box.className = "stx-shell-ai-msg-confirm";
  box.setAttribute(PERSON_ONLY, "");
  const text = document.createElement("span");
  // The server's sentence (the user's language, and why it asks) when given.
  text.textContent = question || `"${label}" deletes or overwrites data. Run it?`;
  const button = document.createElement("button");
  button.type = "button";
  button.dataset.confirmToken = token;
  button.textContent = buttonText || `Confirm: ${label}`;
  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.className = "stx-shell-ai-msg-confirm-cancel";
  cancel.dataset.declineToken = token;
  cancel.textContent = cancelText || "Cancel";
  button.addEventListener("click", () => {
    cancel.disabled = true;
    resend(button, { prompt: buttonText || `Confirm: ${label}`, confirmToken: token });
  });
  cancel.addEventListener("click", () => void cancelCard(box, token));
  box.append(text, button, cancel);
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
  const file = isFileLink(url) ? linkLabel(url) : "";
  // A label that already names the file is not followed by the name again.
  link.textContent = file && !label.includes(file) ? `${label}（${file}）↗` : `${label} ↗`;
  link.title = url;
  const target = sameSiteTarget(url, inEmbeddedFrame());
  if (target) {
    link.target = target;
    link.rel = "noopener";
  }
  msgEl.appendChild(link);
}
