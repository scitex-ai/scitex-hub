/**
 * The neutral line the pane shows before a question when the AI model or the
 * project changed since the last answered turn: once per actual change.
 */

import { clearanceStep, materialStep } from "../../utils/grade-levels";
import { lastScope, type HistoryTurn } from "./embed-conversation";

/** An AI's clearance as the page states it; "" when it is not offered here. */
export function clearanceNow(destinationId: string, doc: Document = document): string {
  const option = [
    ...doc.querySelectorAll<HTMLOptionElement>("[data-ai-destination-select] option"),
  ].find((candidate) => candidate.value === destinationId);
  return option?.dataset.clearance ?? "";
}

/**
 * Whether the server leaves out some of *history* for the AI *destinationId*.
 * It decides by the same rule (assistant/history_clearance.py). Where the page
 * states no clearance for the AI (a user's own key), nothing is left out.
 */
export function isWithheld(
  history: HistoryTurn[],
  destinationId: string,
  doc: Document = document,
): boolean {
  const clearance = clearanceNow(destinationId, doc);
  if (!clearance) return false;
  const own = clearanceStep(clearance, doc);
  return history.some(
    (turn) =>
      turn.destination_id !== destinationId &&
      Math.max(
        materialStep(turn.clearance, doc),
        materialStep(clearanceNow(turn.destination_id ?? "", doc), doc),
      ) > own,
  );
}

/** The page's translated sentence for a conversation that starts afresh. */
export function contextChangedText(doc: Document = document): string {
  const text = doc.querySelector("[data-ai-context-changed]")?.textContent?.trim();
  return text || "The project changed, so a new conversation starts here.";
}

/**
 * The page's translated sentence for a model switch: the conversation
 * continues, or its earlier messages are *withheld* from the new AI.
 */
export function modelSwitchedText(
  destinationId: string,
  doc: Document = document,
  withheld = false,
): string {
  const label =
    [...doc.querySelectorAll<HTMLOptionElement>("[data-ai-destination-select] option")]
      .find((option) => option.value === destinationId)
      ?.textContent?.trim() || destinationId;
  const text =
    doc
      .querySelector(withheld ? "[data-ai-history-withheld]" : "[data-ai-model-switched]")
      ?.textContent?.trim() ||
    (withheld
      ? "Switched the AI model to %(label)s. It may receive less than the AI before, so the earlier messages are not passed on."
      : "Switched the AI model to %(label)s (the conversation continues).");
  return text.replace("%(label)s", label);
}

export interface ChangeNote {
  /** The model changed within the project; the server is told. */
  modelSwitched: boolean;
  /** The sentence to show now, or ``null`` (no change, or already shown). */
  text: string | null;
}

/**
 * What changed since the newest ANSWERED turn. A failed send leaves no scope,
 * so it neither counts as a change nor hides one; *notedScope* (the scope a
 * note was last shown for) keeps a retry from adding a second line.
 */
export function changeNote(
  messagesEl: HTMLElement,
  destinationId: string,
  project: string,
  historyLength: number,
  notedScope: string | null,
  withheld = false,
): ChangeNote {
  const last = lastScope(messagesEl);
  const modelSwitched =
    last !== null &&
    last[1] === project &&
    last[0] !== destinationId &&
    historyLength > 0;
  const projectChanged = last !== null && last[1] !== project;
  const scope = JSON.stringify([destinationId, project]);
  if (!(modelSwitched || projectChanged) || notedScope === scope) {
    return { modelSwitched, text: null };
  }
  return {
    modelSwitched,
    text: modelSwitched ? modelSwitchedText(destinationId, document, withheld) : contextChangedText(),
  };
}
