/**
 * The AI destination line of the chat, and the switcher between destinations.
 *
 * The server lists the destinations this deployment allows (GET
 * /apps/llm/api/model/ -> `destinations`); the user picks one at any time in
 * any `[data-ai-destination-select]` (all stay in sync) and the choice is
 * remembered per browser. The badge carries the chosen destination's id: a
 * request names it, and the server refuses an id it does not list.
 */

import { API_URLS } from "../../utils/api-urls";
import { clearanceStep, levelText } from "../../utils/grade-levels";
import { DESTINATION_EVENT } from "./context-usage";
import { renderErrorBody } from "./request-error";

export const DESTINATION_CHOICE_KEY = "stx-assistant-destination";

export interface ChatDestinationRow {
  id: string;
  provider: string;
  model: string;
  /** The provider's public address; empty for one in our own network. */
  api_base: string;
  label?: string;
  tools?: boolean;
  /** The id of the highest level of material it may receive. */
  clearance?: string;
  /** Where the text goes, for an AI that runs outside this Hub. */
  note?: string;
  /** The model's context window; absent when it is not known. */
  context_tokens?: number;
}

export function setChatRequestState(
  badge: HTMLElement | null,
  state: "blocked" | "sending" | "succeeded" | "failed",
): void {
  const status = badge?.closest<HTMLElement>("[data-ai-status]");
  if (!status) return;
  status.dataset.requestState = state;
  // An answer that arrived proves the route: never keep saying otherwise.
  if (state === "succeeded" && badge?.dataset.destinationId) {
    status.dataset.routeState = "configured";
    delete status.dataset.healthState;
  }
}

function readChoice(): string | null {
  try {
    return window.localStorage.getItem(DESTINATION_CHOICE_KEY);
  } catch {
    return null;
  }
}

function writeChoice(id: string): void {
  try {
    window.localStorage.setItem(DESTINATION_CHOICE_KEY, id);
  } catch {
    /* storage unavailable: the default is used next time */
  }
}

/** The remembered destination when still listed, else the server's default. */
export function chooseDestination(
  rows: ChatDestinationRow[],
  remembered: string | null,
): ChatDestinationRow | null {
  return rows.find((row) => row.id === remembered) ?? rows[0] ?? null;
}

/** ` (may get public files only)`: about the files, not about the chat. */
function clearanceTag(row: ChatDestinationRow): string {
  if (!row.clearance) return "";
  const lowest = clearanceStep(row.clearance) === clearanceStep(undefined);
  return ` (${levelText(lowest ? "tagLowest" : "tag", row.clearance)})`;
}

/** Provider, model and, for a public provider, its address (else empty). */
function exactModel(row: ChatDestinationRow): string {
  return [row.provider, row.model, row.api_base].filter(Boolean).join(" · ");
}

/** What the tag means, for the tooltip. */
function clearanceNote(row: ChatDestinationRow): string {
  return row.clearance
    ? ` · ${levelText("clearance", row.clearance)}`
    : "";
}

export function rowLabel(row: ChatDestinationRow): string {
  return (row.label || `${row.provider} · ${row.model}`) + clearanceTag(row);
}

function showDestination(badge: HTMLElement, row: ChatDestinationRow): void {
  badge.textContent = `${row.provider} · ${row.model}${clearanceTag(row)}`;
  badge.title = `${exactModel(row)}${clearanceNote(row)}`;
  badge.dataset.destinationId = row.id;
  if (row.clearance) badge.dataset.clearance = row.clearance;
  else delete badge.dataset.clearance;
  badge.dataset.contextTokens = String(row.context_tokens ?? "");
  // The context meter measures against the model selected now.
  document.dispatchEvent(new Event(DESTINATION_EVENT));
}

/** The rows and handler the switchers use now (refreshed on every check). */
let switcher: {
  rows: ChatDestinationRow[];
  onChange: (row: ChatDestinationRow) => void;
} = { rows: [], onChange: () => undefined };

function fillSelects(
  rows: ChatDestinationRow[],
  chosen: ChatDestinationRow,
): void {
  const selects = document.querySelectorAll<HTMLSelectElement>(
    "[data-ai-destination-select]",
  );
  for (const select of selects) {
    select.replaceChildren(
      ...rows.map((row) => {
        const option = document.createElement("option");
        option.value = row.id;
        option.textContent = rowLabel(row);
        if (row.clearance) option.dataset.clearance = row.clearance;
        option.title = `${exactModel(row)}${clearanceNote(row)}`;
        return option;
      }),
    );
    select.value = chosen.id;
    // The exact model stands here, not a second time beside the choice.
    select.title = select.selectedOptions[0]?.title ?? "";
    select.disabled = rows.length < 2;
    if (select.dataset.bound === "1") continue;
    select.dataset.bound = "1";
    select.addEventListener("change", () => {
      const row = switcher.rows.find((candidate) => candidate.id === select.value);
      if (row) switcher.onChange(row);
    });
  }
}

/** Where the question goes, in one sentence at the input; empty hides it. */
export function showDestinationNote(note: unknown): void {
  const text = typeof note === "string" ? note : "";
  const places = document.querySelectorAll<HTMLElement>(
    "[data-ai-destination-note]",
  );
  for (const place of places) {
    place.textContent = text;
    place.hidden = !text;
    place.style.display = text ? "block" : "none";
  }
}

export async function refreshChatDestination(
  badge: HTMLElement | null,
): Promise<boolean> {
  if (!badge) return false;
  const status = badge.closest<HTMLElement>("[data-ai-status]");
  if (status) {
    status.dataset.routeState = "checking";
    delete status.dataset.healthState;
  }
  delete badge.dataset.destinationId;
  badge.textContent = status ? "" : "Checking AI destination…";
  badge.style.overflowWrap = "anywhere";
  badge.title = "";
  const unavailable = "The AI is unavailable right now.";
  try {
    const response = await fetch(API_URLS.llm.model, { cache: "no-store" });
    const data = await response.json();
    const { destination } = data;
    showDestinationNote(data.note);
    if (response.ok && destination?.id) {
      const rows: ChatDestinationRow[] = Array.isArray(data.destinations)
        ? data.destinations.filter((row: ChatDestinationRow) => row?.id)
        : [destination];
      const chosen = chooseDestination(rows, readChoice()) ?? destination;
      showDestination(badge, chosen);
      showDestinationNote(chosen.note ?? data.note);
      switcher = {
        rows,
        onChange: (row) => {
          writeChoice(row.id);
          showDestination(badge, row);
          showDestinationNote(row.note ?? data.note);
          fillSelects(rows, row);
        },
      };
      fillSelects(rows, chosen);
      if (status) {
        status.dataset.routeState = "configured";
        status.dataset.destinationCount = String(rows.length);
      }
      return true;
    }
    if (status) {
      badge.textContent = "";
    } else {
      renderErrorBody(badge, data, unavailable);
    }
  } catch {
    badge.textContent = status ? "" : unavailable;
  }
  if (status) status.dataset.routeState = "unavailable";
  return false;
}
