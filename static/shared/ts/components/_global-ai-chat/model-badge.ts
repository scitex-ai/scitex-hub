/** Display the verified destination and keep its identity on the same badge. */

import { API_URLS } from "../../utils/api-urls";
import { renderErrorBody } from "./request-error";

export function setChatRequestState(
  badge: HTMLElement | null,
  state: "blocked" | "sending" | "succeeded" | "failed",
): void {
  const status = badge?.closest<HTMLElement>("[data-ai-status]");
  if (status) status.dataset.requestState = state;
}

export async function refreshChatDestination(
  badge: HTMLElement | null,
): Promise<boolean> {
  if (!badge) return false;
  const status = badge.closest<HTMLElement>("[data-ai-status]");
  const plan = status?.querySelector<HTMLElement>("[data-ai-plan]");
  const planName = plan?.querySelector<HTMLElement>("[data-ai-plan-name]");
  if (status) {
    status.dataset.routeState = "checking";
    delete status.dataset.healthState;
  }
  if (plan) plan.hidden = true;
  delete badge.dataset.destinationId;
  badge.textContent = status ? "" : "Checking AI destination…";
  badge.style.overflowWrap = "anywhere";
  badge.title = "";
  const unavailable = "AI destination unavailable";
  try {
    const response = await fetch(API_URLS.llm.model, { cache: "no-store" });
    const data = await response.json();
    const { destination } = data;
    if (plan && planName && typeof data.planned_destination === "string") {
      planName.textContent = data.planned_destination;
      plan.hidden = !data.planned_destination;
    }
    if (response.ok && destination?.id) {
      badge.textContent = `${destination.provider} · ${destination.model} · ${destination.api_base}`;
      badge.title = destination.api_base;
      badge.dataset.destinationId = destination.id;
      if (status) {
        status.dataset.routeState = "configured";
        if (typeof data.health === "string") status.dataset.healthState = data.health;
      }
      return true;
    }
    renderErrorBody(badge, data, unavailable);
  } catch {
    badge.textContent = unavailable;
  }
  if (status) status.dataset.routeState = "unavailable";
  return false;
}
