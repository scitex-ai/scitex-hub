/**
 * Small actions under an assistant answer: copy it, and open a page the
 * assistant opened for the user (e.g. Live Paper after a Writer compile).
 */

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

/** A "Copy" button under one answer; copies the answer as written. */
export function appendCopyButton(msgEl: HTMLElement, text: string): void {
  if (!text.trim() || msgEl.querySelector(":scope > .stx-shell-ai-msg-copy")) return;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "stx-shell-ai-msg-copy";
  button.dataset.copyAnswer = "";
  const label = "Copy";
  button.textContent = label;
  button.title = "Copy this answer";
  button.addEventListener("click", async () => {
    const copied = await copyText(text);
    button.textContent = copied ? "Copied" : "Select the text to copy";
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

/** Name of the event a Confirm button sends up to the chat (chat-mode.ts). */
export const CONFIRM_EVENT = "stx-ai-confirm";

export interface ConfirmDetail {
  token: string;
  label: string;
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
): void {
  const box = document.createElement("div");
  box.className = "stx-shell-ai-msg-confirm";
  const text = document.createElement("span");
  text.textContent = `"${label}" deletes or overwrites data. Run it?`;
  const button = document.createElement("button");
  button.type = "button";
  button.dataset.confirmToken = token;
  button.textContent = `Confirm: ${label}`;
  button.addEventListener("click", () => {
    button.disabled = true;
    button.dispatchEvent(
      new CustomEvent<ConfirmDetail>(CONFIRM_EVENT, {
        detail: { token, label },
        bubbles: true,
      }),
    );
  });
  box.append(text, button);
  msgEl.appendChild(box);
}

/** Call ``handler`` when a Confirm button inside ``container`` is clicked. */
export function onConfirm(
  container: HTMLElement | null,
  handler: (detail: ConfirmDetail) => void,
): void {
  container?.addEventListener(CONFIRM_EVENT, (event) => {
    handler((event as CustomEvent<ConfirmDetail>).detail);
  });
}

/** A link to the page the assistant opened, kept in the answer. */
export function appendOpenLink(msgEl: HTMLElement, url: string, label: string): void {
  const link = document.createElement("a");
  link.className = "stx-shell-ai-msg-open";
  link.href = url;
  link.textContent = `Open ${label}`;
  msgEl.appendChild(link);
}
