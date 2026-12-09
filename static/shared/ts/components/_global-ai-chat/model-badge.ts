/** Display the verified destination and keep its identity on the same badge. */

import { API_URLS } from "../../utils/api-urls";

export async function refreshChatDestination(badge: HTMLElement | null): Promise<void> {
  if (!badge) return;
  delete badge.dataset.destinationId;
  badge.textContent = "Checking AI destination…";
  badge.style.overflowWrap = "anywhere";
  try {
    const response = await fetch(API_URLS.llm.model, { cache: "no-store" });
    const { destination } = await response.json();
    if (response.ok && destination?.id) {
      badge.textContent = `${destination.provider} · ${destination.model} · ${destination.api_base}`;
      badge.title = destination.api_base;
      badge.dataset.destinationId = destination.id;
      return;
    }
  } catch {
    // The provider state is unknown. Leave sending blocked.
  }
  const link = document.createElement("a");
  link.href = "/accounts/settings/ai-providers/";
  link.className = "ai-model-configure-link";
  link.textContent = "AI destination unavailable";
  badge.replaceChildren(link);
  badge.title = "";
}
