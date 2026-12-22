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
import { showAccessNotice, showRecordNotice } from "./record-notice";
import { DESTINATION_EVENT } from "./context-usage";
import { renderErrorBody } from "./request-error";

export const DESTINATION_CHOICE_KEY = "stx-assistant-destination";

export interface ChatDestinationRow {
  id: string;
  provider: string;
  model: string;
  api_base: string;
  label?: string;
  tools?: boolean;
  /** The highest material grade it may receive (public, internal, confidential). */
  clearance?: string;
  /** Its turns are recorded: the sentence shown before sending ("" = not). */
  record_notice?: string;
  /** Days its records are kept. */
  record_days?: number;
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

/** ` [confidential]`: the grade word a project's `.scitex/grades.yaml` uses. */
function clearanceTag(row: ChatDestinationRow): string {
  return row.clearance ? ` [${row.clearance}]` : "";
}

/** What the tag means, for the tooltip. */
function clearanceNote(row: ChatDestinationRow): string {
  return row.clearance
    ? ` · receives materials graded up to ${row.clearance}`
    : "";
}

export function rowLabel(row: ChatDestinationRow): string {
  return (row.label || `${row.provider} · ${row.model}`) + clearanceTag(row);
}

function showDestination(badge: HTMLElement, row: ChatDestinationRow): void {
  badge.textContent = `${row.provider} · ${row.model}${clearanceTag(row)}`;
  badge.title = row.api_base + clearanceNote(row);
  badge.dataset.destinationId = row.id;
  if (row.clearance) badge.dataset.clearance = row.clearance;
  else delete badge.dataset.clearance;
  showRecordNotice(badge, row.record_notice, row.record_days);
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
        option.title = `${row.provider} · ${row.model} · ${row.api_base}${clearanceNote(row)}`;
        return option;
      }),
    );
    select.value = chosen.id;
    select.disabled = rows.length < 2;
    if (select.dataset.bound === "1") continue;
    select.dataset.bound = "1";
    select.addEventListener("change", () => {
      const row = switcher.rows.find((candidate) => candidate.id === select.value);
      if (row) switcher.onChange(row);
    });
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
  showRecordNotice(badge, "");
  showAccessNotice(badge, "");
  badge.textContent = status ? "" : "Checking AI destination…";
  badge.style.overflowWrap = "anywhere";
  badge.title = "";
  const unavailable = "The AI is unavailable right now.";
  try {
    const response = await fetch(API_URLS.llm.model, { cache: "no-store" });
    const data = await response.json();
    const { destination } = data;
    if (response.ok && destination?.id) {
      const rows: ChatDestinationRow[] = Array.isArray(data.destinations)
        ? data.destinations.filter((row: ChatDestinationRow) => row?.id)
        : [destination];
      const chosen = chooseDestination(rows, readChoice()) ?? destination;
      showDestination(badge, chosen);
      switcher = {
        rows,
        onChange: (row) => {
          writeChoice(row.id);
          showDestination(badge, row);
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
      // Why there is no AI: no approval, or a mistake in the list.
      if (["approval_required", "configuration"].includes(data.category))
        showAccessNotice(badge, data.message);
    } else {
      renderErrorBody(badge, data, unavailable);
    }
  } catch {
    badge.textContent = status ? "" : unavailable;
  }
  if (status) status.dataset.routeState = "unavailable";
  return false;
}
