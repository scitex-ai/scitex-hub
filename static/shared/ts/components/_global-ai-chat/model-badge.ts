/** Display the verified destination and keep its identity on the same badge. */

import { API_URLS } from "../../utils/api-urls";
import { renderErrorBody } from "./request-error";

export async function refreshChatDestination(
  badge: HTMLElement | null,
): Promise<boolean> {
  if (!badge) return false;
  delete badge.dataset.destinationId;
  badge.textContent = "Checking AI destination…";
  badge.style.overflowWrap = "anywhere";
  badge.title = "";
  const unavailable = "AI destination unavailable";
  try {
    const response = await fetch(API_URLS.llm.model, { cache: "no-store" });
    const data = await response.json();
    const { destination } = data;
    if (response.ok && destination?.id) {
      badge.textContent = `${destination.provider} · ${destination.model} · ${destination.api_base}`;
      badge.title = destination.api_base;
      badge.dataset.destinationId = destination.id;
      return true;
    }
    renderErrorBody(badge, data, unavailable);
  } catch {
    badge.textContent = unavailable;
  }
  return false;
}
