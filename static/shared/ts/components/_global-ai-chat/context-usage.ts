/**
 * The pane's context meter: how much context the AI's last turn used of the
 * model's window, and, opened, what used it (operator, 2026-12-22, uid 3546).
 *
 * Every number is the server's (``context_usage`` stream events,
 * assistant/context_usage.py); this file only shows them in the markup of
 * templates/chat/partials/context_usage.html, whose texts are translated. The
 * measured turn is saved with its answer, so a reload shows it again.
 */

export type ContextPart =
  | "instructions"
  | "skill"
  | "tools"
  | "history"
  | "message"
  | "tool_results";

export interface ContextUsage {
  /** Prompt tokens of the turn's largest request. */
  used: number;
  /** ``provider``: the total is the provider's count; the split is not. */
  source: "provider" | "estimate";
  /** The model's context window; absent when it is not known. */
  window?: number;
  /** The destination it was measured with (id, name). */
  destination?: string;
  label?: string;
  images?: number;
  /** Oldest messages of the conversation that did not fit; absent when none. */
  history_left_out?: number;
  parts: Record<ContextPart, number>;
  tools: {
    offered: number;
    available: number;
    /** Costliest first; the unnamed last one sums the rest. */
    groups: { name: string; tools: number; tokens: number }[];
  };
}

/** Dispatched on ``document`` when the switcher's badge names a model. */
export const DESTINATION_EVENT = "stx-assistant-destination";

/** Percent of the window from which the meter warns, and alarms. */
const WARN_PERCENT = 70;
const HIGH_PERCENT = 90;

let current: ContextUsage | null = null;

/** One piece of what the AI was given (assistant/context_text.py). */
export interface ContextSection {
  part: "instructions" | "tools" | "history" | "note" | "message";
  role?: string;
  text: string;
  count?: number;
  /** Characters sent but not listed here. */
  cut?: number;
}

/** Of the newest turn, in this page only: it is never stored. */
let given: ContextSection[] = [];

function sectionLabel(host: HTMLElement, section: ContextSection): string {
  const texts = host.dataset;
  switch (section.part) {
    case "instructions":
      return texts.textInstructions ?? "";
    case "tools":
      return `${texts.textTools ?? ""} (${section.count ?? 0})`;
    case "note":
      return texts.textNote ?? "";
    case "message":
      return texts.textMessage ?? "";
    default:
      return (
        (section.role === "assistant"
          ? texts.textHistoryAssistant
          : texts.textHistoryUser) ?? ""
      );
  }
}

function sectionItem(host: HTMLElement, section: ContextSection): HTMLElement {
  const item = document.createElement("li");
  const details = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = sectionLabel(host, section);
  const text = document.createElement("pre");
  text.tabIndex = 0;
  text.textContent = section.text;
  details.append(summary, text);
  if (section.cut) {
    const cut = document.createElement("p");
    cut.textContent = fill(host.dataset.textCut, { count: exact(section.cut) });
    details.append(cut);
  }
  item.append(details);
  return item;
}

/** List what the AI was given, in the order it was sent; the text on demand. */
export function showContextText(sections: unknown): void {
  given = Array.isArray(sections) ? (sections as ContextSection[]) : [];
  const host = document.querySelector<HTMLElement>("[data-context-text]");
  if (!host) return;
  host.hidden = given.length === 0;
  host
    .querySelector("[data-context-sections]")!
    .replaceChildren(...given.map((section) => sectionItem(host, section)));
}

/** *value* (an event or a saved record) as a usage, or null when it is none. */
export function asContextUsage(value: unknown): ContextUsage | null {
  const usage = value as Partial<ContextUsage> | null | undefined;
  if (typeof usage?.used !== "number" || !usage.parts || !usage.tools) return null;
  const { type: _type, ...rest } = usage as ContextUsage & { type?: string };
  return rest;
}

function fill(text: string | undefined, values: Record<string, string>): string {
  return (text ?? "").replace(/\{(\w+)\}/g, (all, key: string) => values[key] ?? all);
}

function exact(value: number): string {
  return new Intl.NumberFormat(document.documentElement.lang || "en").format(value);
}

/** ``6.1K``: the same short form in every language. */
function short(value: number): string {
  return new Intl.NumberFormat("en", {
    notation: "compact",
    maximumSignificantDigits: value < 1000 ? 3 : value < 100_000 ? 2 : 3,
  }).format(value);
}

function percentOf(value: number, whole: number): number {
  return whole > 0 ? Math.min(100, Math.round((100 * value) / whole)) : 0;
}

function setBar(host: Element | null, percent: number): void {
  const bar = host?.querySelector<HTMLElement>(":scope > span");
  if (bar) bar.style.width = `${percent}%`;
}

/** The model selected now (model-badge.ts); null while it is being checked. */
function selectedModel(): { id: string; limit?: number } | null {
  const badge = document.getElementById("stx-shell-ai-model-badge");
  const id = badge?.dataset.destinationId;
  return id ? { id, limit: Number(badge?.dataset.contextTokens) || undefined } : null;
}

function notes(root: HTMLElement, usage: ContextUsage, limit?: number): string {
  const text = root.dataset;
  const lines = [usage.source === "provider" ? text.textCounted : text.textEstimated];
  if (usage.images) lines.push(text.textImages);
  if (!limit) lines.push(text.textNoWindow);
  const selected = selectedModel();
  if (selected && usage.destination && selected.id !== usage.destination)
    lines.push(fill(text.textSwitched, { model: usage.label || usage.destination }));
  return lines.filter(Boolean).join(" ");
}

function groupRow(name: string, tools: number, tokens: number): HTMLElement {
  const row = document.createElement("tr");
  const head = document.createElement("th");
  head.scope = "row";
  head.textContent = `${name} ×${tools}`;
  const cell = document.createElement("td");
  cell.textContent = exact(tokens);
  row.append(head, cell);
  return row;
}

function drawBreakdown(root: HTMLElement, usage: ContextUsage): void {
  for (const row of root.querySelectorAll<HTMLElement>("[data-context-part]")) {
    const tokens = usage.parts[row.dataset.contextPart as ContextPart] ?? 0;
    row.querySelector("[data-context-tokens]")!.textContent = exact(tokens);
    setBar(row.querySelector(".stx-context-bar"), percentOf(tokens, usage.used));
  }
  const { offered, available, groups } = usage.tools;
  // A model without tools is offered none: no "0 of 0".
  root.querySelector("[data-context-tool-count]")!.textContent = available
    ? fill(root.dataset.textToolCount, {
        offered: exact(offered),
        available: exact(available),
      })
    : "";
  root.querySelector("[data-context-groups]")!.replaceChildren(
    ...groups.map((g) =>
      groupRow(g.name || (root.dataset.textOtherPackages ?? ""), g.tools, g.tokens),
    ),
  );
  root.querySelector<HTMLElement>("[data-context-packages]")!.hidden = !groups.length;
}

/** Always in sight, not only in the breakdown: the AI is not forgetful. */
function drawLeftOut(root: HTMLElement, count: number): void {
  const line = root.querySelector<HTMLElement>("[data-context-left-out]");
  if (!line) return;
  line.hidden = count === 0;
  line.textContent = count ? fill(root.dataset.textLeftOut, { count: exact(count) }) : "";
}

function draw(): void {
  const root = document.querySelector<HTMLElement>("[data-ai-context]");
  if (!root) return;
  root.hidden = current === null;
  if (!current) {
    setOpen(root, false);
    return;
  }
  const usage = current;
  const selected = selectedModel();
  const limit = selected ? selected.limit : usage.window;
  const about = usage.source === "provider" ? "" : "≈";
  const used = about + exact(usage.used);
  const percent = limit ? percentOf(usage.used, limit) : 0;
  const total = limit
    ? fill(root.dataset.textExact, {
        used,
        window: exact(limit),
        percent: `${percent}%`,
      })
    : fill(root.dataset.textShort, { used });
  root.dataset.level =
    percent >= HIGH_PERCENT ? "high" : percent >= WARN_PERCENT ? "warn" : "ok";
  const bar = root.querySelector<HTMLElement>("[data-context-bar]")!;
  bar.hidden = !limit;
  setBar(bar, percent);
  root.querySelector("[data-context-amount]")!.textContent = limit
    ? `${about}${short(usage.used)} / ${short(limit)}`
    : fill(root.dataset.textShort, { used: about + short(usage.used) });
  const toggle = root.querySelector<HTMLElement>("[data-context-toggle]")!;
  toggle.setAttribute("aria-label", fill(root.dataset.textLabel, { amount: total }));
  root.querySelector("[data-context-total]")!.textContent = total;
  drawBreakdown(root, usage);
  drawLeftOut(root, usage.history_left_out ?? 0);
  root.querySelector("[data-context-note]")!.textContent = notes(root, usage, limit);
}

function setOpen(root: HTMLElement, open: boolean): void {
  root.querySelector<HTMLElement>("[data-context-panel]")!.hidden = !open;
  root
    .querySelector("[data-context-toggle]")!
    .setAttribute("aria-expanded", String(open));
}

/** Show *usage* (null: no turn has run in this conversation). */
export function showContextUsage(usage: ContextUsage | null): void {
  current = usage;
  if (usage === null) showContextText([]);
  draw();
}

/** Show the newest measured turn of a reopened conversation, if any. */
export function restoreContextUsage(
  messages: { context_usage?: unknown; contextUsage?: unknown }[],
): void {
  const saved = messages
    .map((m) => asContextUsage(m.context_usage ?? m.contextUsage))
    .filter((usage) => usage !== null);
  // The text belongs to the turn it was sent with, not to another conversation.
  showContextText([]);
  showContextUsage(saved[saved.length - 1] ?? null);
}

// The switcher announces the selected model: its window replaces the last one's.
document.addEventListener(DESTINATION_EVENT, draw);

/** Wire the meter: click or Enter opens the breakdown, Escape closes it. */
export function initContextMeter(): void {
  const root = document.querySelector<HTMLElement>("[data-ai-context]");
  const toggle = root?.querySelector<HTMLElement>("[data-context-toggle]");
  const panel = root?.querySelector<HTMLElement>("[data-context-panel]");
  if (!root || !toggle || !panel) return;
  toggle.addEventListener("click", () => {
    setOpen(root, panel.hidden);
    // A long breakdown scrolls with the keyboard too.
    if (!panel.hidden) panel.focus();
  });
  root.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || panel.hidden) return;
    event.stopPropagation();
    setOpen(root, false);
    toggle.focus();
  });
  document.addEventListener("click", (event) => {
    if (!panel.hidden && !root.contains(event.target as Node)) setOpen(root, false);
  });
  draw();
}
