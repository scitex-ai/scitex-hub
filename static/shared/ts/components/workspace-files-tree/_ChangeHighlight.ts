/**
 * Workspace Files Tree - change highlight
 *
 * Operator, 2026-12-21: 「ai が何かしたときに feedback が欲しい」. After the
 * tree reloads for file changes (repo monitor fs_events), the changed entries
 * flash for a few seconds; the AI's changes (actor "agent", announced by the
 * Hub: apps/infra/project_app/services/file_changes.py) also get an "AI"
 * badge. A change inside a collapsed folder marks the nearest folder shown.
 */

import type { FsEvent } from "../repo-monitor/types";

/** How long an entry stays marked. */
export const HIGHLIGHT_MS = 6000;
export const CHANGED_CLASS = "wft-changed";
export const AGENT_CLASS = "wft-changed--agent";
export const BADGE_CLASS = "wft-change-badge";

function itemAt(container: ParentNode, path: string): HTMLElement | null {
  for (const el of container.querySelectorAll<HTMLElement>(".wft-item")) {
    if (el.dataset.path === path) return el;
  }
  return null;
}

/** Rendered and not inside a collapsed folder. */
function isShown(el: HTMLElement): boolean {
  let children = el.closest<HTMLElement>(".wft-children");
  while (children) {
    if (!children.classList.contains("expanded")) return false;
    children = children.parentElement?.closest<HTMLElement>(".wft-children") ?? null;
  }
  return true;
}

function parentOf(path: string): string {
  const cut = path.lastIndexOf("/");
  return cut > 0 ? path.slice(0, cut) : "";
}

/**
 * The entry that shows a change of `path`: the entry itself, else (deleted,
 * or inside a collapsed folder) its nearest shown ancestor folder.
 */
export function changeTarget(
  container: ParentNode,
  path: string,
  event: FsEvent["event"],
): HTMLElement | null {
  let current = event === "delete" ? parentOf(path) : path;
  while (current) {
    const el = itemAt(container, current);
    if (el && isShown(el)) return el;
    current = parentOf(current);
  }
  return null;
}

/**
 * Mark the entries of `events`; returns the marked elements.
 * `agentLabel` is the badge's tooltip ("Updated by AI", translated).
 */
export function highlightChanges(
  container: ParentNode,
  events: FsEvent[],
  agentLabel: string,
): HTMLElement[] {
  const marked = new Map<HTMLElement, boolean>();
  for (const ev of events) {
    if (ev.initial) continue;
    const el = changeTarget(container, ev.path, ev.event);
    if (!el) continue;
    marked.set(el, (marked.get(el) ?? false) || ev.actor === "agent");
  }
  let firstAgent: HTMLElement | null = null;
  for (const [el, byAgent] of marked) {
    el.classList.add(CHANGED_CLASS);
    if (byAgent) {
      el.classList.add(AGENT_CLASS);
      if (!el.querySelector(`.${BADGE_CLASS}`)) {
        const badge = document.createElement("span");
        badge.className = BADGE_CLASS;
        badge.textContent = "AI";
        badge.title = agentLabel;
        badge.setAttribute("aria-label", agentLabel);
        const name = el.querySelector(".wft-name");
        if (name) name.after(badge);
        else el.appendChild(badge);
      }
      firstAgent ??= el;
    }
    setTimeout(() => {
      el.classList.remove(CHANGED_CLASS, AGENT_CLASS);
      el.querySelector(`.${BADGE_CLASS}`)?.remove();
    }, HIGHLIGHT_MS);
  }
  firstAgent?.scrollIntoView?.({ block: "nearest" });
  return [...marked.keys()];
}
