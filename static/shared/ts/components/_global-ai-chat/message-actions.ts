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

/** A link to the page the assistant opened, kept in the answer. */
export function appendOpenLink(msgEl: HTMLElement, url: string, label: string): void {
  const link = document.createElement("a");
  link.className = "stx-shell-ai-msg-open";
  link.href = url;
  link.textContent = `Open ${label}`;
  msgEl.appendChild(link);
}
