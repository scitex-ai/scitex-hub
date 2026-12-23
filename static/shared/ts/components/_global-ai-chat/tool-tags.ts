/**
 * Tool tag rendering for AI chat message bubbles.
 */

import { word } from "../../utils/page-words";

/**
 * One tag per tool. An app operation's tag shows its short title; the full
 * ``summary`` is the tag's hover text (title attribute) and accessible
 * description.
 */
export function appendToolTags(
  msgEl: HTMLElement,
  tools: string[],
  summary?: string,
): void {
  let toolsDiv = msgEl.querySelector<HTMLElement>(".stx-shell-ai-tools");
  if (!toolsDiv) {
    toolsDiv = document.createElement("div");
    toolsDiv.className = "stx-shell-ai-tools";
    msgEl.appendChild(toolsDiv);
  }
  for (const name of tools) {
    const tag = document.createElement("span");
    tag.className = "stx-shell-ai-tool-tag";
    tag.dataset.toolName = name;
    tag.textContent = name;
    if (summary) {
      tag.title = summary;
      tag.setAttribute("aria-description", summary);
    }
    toolsDiv.appendChild(tag);
  }
}

/** A running step shows its seconds from here on (short steps stay calm). */
export const CLOCK_AFTER_MS = 3000;

/**
 * Tick the seconds of the newest tag of a step until it ends or leaves the
 * page: "Write the issue · 12 s". ``markToolStatus`` replaces the text.
 */
export function startToolClock(msgEl: HTMLElement, name: string): void {
  const tag = newestTag(msgEl, name);
  if (!tag || tag.dataset.status) return;
  const began = Date.now();
  const timer = window.setInterval(() => {
    if (tag.dataset.status || !tag.isConnected) {
      window.clearInterval(timer);
      return;
    }
    const passed = Date.now() - began;
    if (passed >= CLOCK_AFTER_MS)
      tag.textContent = `${name} · ${Math.floor(passed / 1000)} s`;
  }, 1000);
}

function newestTag(msgEl: HTMLElement, name: string): HTMLElement | undefined {
  const tags = Array.from(
    msgEl.querySelectorAll<HTMLElement>(".stx-shell-ai-tool-tag"),
  ).filter((tag) => tag.dataset.toolName === name);
  return tags[tags.length - 1];
}

const STEP_STATUS_TEXT: Record<string, string> = {
  ok: "done",
  failed: "failed",
  timeout: "timed out",
  refused: "not run (limit)",
  needs_confirmation: "waiting for your confirmation",
  skipped: "skipped",
  running: "running",
};

/** How a step ended, in the page's language. */
function endText(status: string): string {
  return word(STEP_STATUS_TEXT[status] ?? status);
}

/**
 * Mark the newest tag of a step with how it ended: "Run survey · done 1.2 s".
 * The status is also a data attribute, so styles and tests can read it.
 * ``note`` is the server's own sentence in the user's language (a step still
 * running: 「まだ処理中です（120 秒経過）…」); it replaces the status text.
 * ``image`` is the Apptainer image a SciTeX container tool ran on
 * ("sandbox-20261222_101500 (pinned)"); it is added as "· image: …".
 * ``title`` is what the step made, in its own words; it takes the name's place.
 */
export function markToolStatus(
  msgEl: HTMLElement,
  name: string,
  status: string,
  durationMs?: number,
  note?: string,
  image?: string,
  detail?: string,
  title?: string,
): void {
  const tags = Array.from(
    msgEl.querySelectorAll<HTMLElement>(".stx-shell-ai-tool-tag"),
  ).filter((tag) => tag.dataset.toolName === name);
  const tag = tags[tags.length - 1];
  if (!tag || tag.dataset.status) return;
  tag.dataset.status = status;
  if (detail) attachToolDetail(tag, detail);
  const shown = title || name;
  const ranOn = image ? ` · image: ${image}` : "";
  if (image) tag.dataset.image = image;
  if (note) {
    tag.textContent = `${shown} · ${note}${ranOn}`;
    return;
  }
  const text = endText(status);
  const seconds =
    typeof durationMs === "number" && durationMs > 0
      ? ` ${(durationMs / 1000).toFixed(1)} s`
      : "";
  tag.textContent = `${shown} · ${text}${seconds}${ranOn}`;
}

/**
 * The step's result or error (``tool_end.detail``, at most 2 KB, secrets
 * masked by the server): the tag opens and closes it, by click or Enter.
 * Run12 (2026-12-22): four failed figure calls showed only "failed 34.4 s".
 */
export function attachToolDetail(tag: HTMLElement, detail: string): void {
  tag.dataset.detail = detail;
  tag.setAttribute("role", "button");
  tag.tabIndex = 0;
  tag.setAttribute("aria-expanded", "false");
  const toggle = (): void => {
    const open = tag.nextElementSibling;
    if (open?.classList.contains("stx-shell-ai-tool-detail")) {
      open.remove();
      tag.setAttribute("aria-expanded", "false");
      return;
    }
    const pre = document.createElement("pre");
    pre.className = "stx-shell-ai-tool-detail";
    pre.textContent = detail;
    tag.insertAdjacentElement("afterend", pre);
    tag.setAttribute("aria-expanded", "true");
  };
  tag.addEventListener("click", toggle);
  tag.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      toggle();
    }
  });
}

/** One step's tag as a saved message keeps it (``ChatMessage.tools_used``). */
export interface ToolStep {
  name: string;
  status?: string;
  duration_ms?: number;
  note?: string;
  image?: string;
  detail?: string;
  title?: string;
}

/** A saved message's tags: names, or steps with their outcome and detail. */
export function appendSavedToolTags(
  msgEl: HTMLElement,
  tools: Array<string | ToolStep>,
): void {
  for (const tool of tools) {
    const step = typeof tool === "string" ? { name: tool } : tool;
    if (!step?.name) continue;
    appendToolTags(msgEl, [step.name]);
    if (step.status)
      markToolStatus(
        msgEl,
        step.name,
        step.status,
        step.duration_ms,
        step.note,
        step.image,
        step.detail,
        step.title,
      );
  }
}

/** One sub-step a composite operation reported (``tool_end.steps``). */
export interface SubStep {
  label: string;
  seconds?: number;
  status?: string;
}

/**
 * The ordered sub-steps of a step (find → register → read → figures → write),
 * as a small list right under that step's newest tag.
 */
export function appendSubSteps(
  msgEl: HTMLElement,
  name: string,
  steps: SubStep[],
): HTMLElement | null {
  const tags = Array.from(
    msgEl.querySelectorAll<HTMLElement>(".stx-shell-ai-tool-tag"),
  ).filter((tag) => tag.dataset.toolName === name);
  const tag = tags[tags.length - 1];
  const rows = steps.filter((s) => typeof s?.label === "string" && s.label);
  if (!tag || !rows.length) return null;
  // What the step reported while it ran gives way to the newer list.
  const shown = tag.nextElementSibling;
  if (shown?.classList.contains("stx-shell-ai-substeps")) shown.remove();
  const list = document.createElement("ol");
  list.className = "stx-shell-ai-substeps";
  for (const step of rows) {
    const item = document.createElement("li");
    if (step.status) item.dataset.status = step.status;
    const status = step.status ? ` · ${endText(step.status)}` : "";
    const seconds =
      typeof step.seconds === "number" ? ` ${step.seconds.toFixed(1)} s` : "";
    item.textContent = `${step.label}${status}${seconds}`;
    list.appendChild(item);
  }
  tag.insertAdjacentElement("afterend", list);
  return list;
}

/**
 * A step ended without its own list: what it reported last ended with it.
 * A step the pane stopped waiting for ("running") keeps its line as it is.
 */
export function settleSubSteps(msgEl: HTMLElement, name: string, status: string): void {
  if (status === "running") return;
  const list = newestTag(msgEl, name)?.nextElementSibling;
  if (!list?.classList.contains("stx-shell-ai-substeps")) return;
  const last = list.querySelector<HTMLElement>('li[data-status="running"]');
  if (!last) return;
  const running = ` · ${endText("running")}`;
  last.dataset.status = status;
  last.textContent = (last.textContent ?? "").replace(
    running,
    ` · ${endText(status)}`,
  );
}
