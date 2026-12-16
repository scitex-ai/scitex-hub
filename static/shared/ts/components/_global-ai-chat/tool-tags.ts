/**
 * Tool tag rendering for AI chat message bubbles.
 */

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

const STEP_STATUS_TEXT: Record<string, string> = {
  ok: "done",
  failed: "failed",
  timeout: "timed out",
  refused: "not run (limit)",
  needs_confirmation: "waiting for your confirmation",
};

/**
 * Mark the newest tag of a step with how it ended: "Run survey · done 1.2 s".
 * The status is also a data attribute, so styles and tests can read it.
 */
export function markToolStatus(
  msgEl: HTMLElement,
  name: string,
  status: string,
  durationMs?: number,
): void {
  const tags = Array.from(
    msgEl.querySelectorAll<HTMLElement>(".stx-shell-ai-tool-tag"),
  ).filter((tag) => tag.dataset.toolName === name);
  const tag = tags[tags.length - 1];
  if (!tag || tag.dataset.status) return;
  tag.dataset.status = status;
  const text = STEP_STATUS_TEXT[status] ?? status;
  const seconds =
    typeof durationMs === "number" && durationMs > 0
      ? ` ${(durationMs / 1000).toFixed(1)} s`
      : "";
  tag.textContent = `${name} · ${text}${seconds}`;
}
