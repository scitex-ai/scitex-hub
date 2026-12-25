/** Switching the AI destination from the pane, and app pages it may open. */

import { afterEach, describe, expect, it, vi } from "vitest";

import {
  DESTINATION_CHOICE_KEY,
  chooseDestination,
  refreshChatDestination,
  rowLabel,
  setChatRequestState,
} from "@/components/_global-ai-chat/model-badge";
import { THREE, forgetPageLevels, statePageLevels } from "../grade-levels-page";
import {
  isAppPagePath,
  parentNavigationPath,
} from "@/components/_site-dock/embed-navigation";

const ROWS = [
  { id: "a", provider: "Groq", model: "gpt-oss-20b", api_base: "https://g/v1", label: "Groq" },
  { id: "b", provider: "TSUBAME", model: "qwen3", api_base: "https://t/v1", label: "Qwen · TSUBAME" },
];

function mountStatus(): HTMLElement {
  document.body.innerHTML = `
    <div data-ai-status data-route-state="checking">
      <select data-ai-destination-select></select>
      <span id="stx-shell-ai-model-badge"></span>
    </div>
    <span data-ai-destination-note hidden></span>
    <select data-ai-destination-select id="welcome"></select>`;
  return document.getElementById("stx-shell-ai-model-badge") as HTMLElement;
}

function serve(body: unknown): void {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify(body), { status: 200 })),
  );
}

afterEach(() => {
  forgetPageLevels();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  document.body.innerHTML = "";
});

describe("AI destination switcher", () => {
  it("names each destination with the material grade it may receive", () => {
    // Arrange
    statePageLevels(THREE, "internal");
    const cleared = { ...ROWS[1], clearance: "confidential" };
    // Act
    const labels = [rowLabel(cleared), rowLabel(ROWS[0])];
    // Assert
    expect(labels).toEqual(["Qwen · TSUBAME (may get files up to confidential)", "Groq"]);
  });

  it("shows the chosen destination's clearance on the badge", async () => {
    // Arrange
    statePageLevels(THREE, "internal");
    const badge = mountStatus();
    const row = { ...ROWS[0], clearance: "public" };
    serve({ success: true, destination: row, destinations: [row] });
    // Act
    await refreshChatDestination(badge);
    // Assert
    expect([badge.textContent, badge.dataset.clearance]).toEqual([
      "Groq · gpt-oss-20b (may get public files only)",
      "public",
    ]);
  });

  it("keeps a remembered choice only while the server still lists it", () => {
    // Arrange
    const remembered = "b";
    // Act
    const kept = chooseDestination(ROWS, remembered);
    const dropped = chooseDestination(ROWS, "gone");
    // Assert
    expect([kept?.id, dropped?.id, chooseDestination([], "b")]).toEqual(["b", "a", null]);
  });

  it("fills every switcher, and a change re-targets the next request", async () => {
    // Arrange
    const badge = mountStatus();
    serve({ success: true, destination: ROWS[0], destinations: ROWS });
    await refreshChatDestination(badge);
    const welcome = document.getElementById("welcome") as HTMLSelectElement;
    // Act
    welcome.value = "b";
    welcome.dispatchEvent(new Event("change"));
    // Assert
    const selects = [...document.querySelectorAll<HTMLSelectElement>("[data-ai-destination-select]")];
    expect([
      selects.map((s) => [...s.options].map((o) => o.textContent)),
      selects.map((s) => s.value),
      badge.dataset.destinationId,
      badge.textContent,
      window.localStorage.getItem(DESTINATION_CHOICE_KEY),
    ]).toEqual([
      [["Groq", "Qwen · TSUBAME"], ["Groq", "Qwen · TSUBAME"]],
      ["b", "b"],
      "b",
      "TSUBAME · qwen3",
      "b",
    ]);
  });

  it("says where the text goes for the AI chosen now, and nothing for our own", async () => {
    // Arrange
    const badge = mountStatus();
    const outside = { ...ROWS[0], note: "Sent to Groq (USA)." };
    serve({ success: true, destination: outside, destinations: [outside, ROWS[1]] });
    await refreshChatDestination(badge);
    const note = document.querySelector<HTMLElement>("[data-ai-destination-note]")!;
    const before = [note.textContent, note.hidden];
    const welcome = document.getElementById("welcome") as HTMLSelectElement;
    // Act
    welcome.value = "b";
    welcome.dispatchEvent(new Event("change"));
    // Assert
    expect([before, [note.textContent, note.hidden]]).toEqual([
      ["Sent to Groq (USA).", false],
      ["", true],
    ]);
  });

  it("a successful answer clears an earlier 'unavailable' state", async () => {
    // Arrange
    const badge = mountStatus();
    serve({ success: true, destination: ROWS[0], destinations: ROWS });
    await refreshChatDestination(badge);
    const status = badge.closest<HTMLElement>("[data-ai-status]")!;
    status.dataset.routeState = "unavailable";
    status.dataset.healthState = "unavailable";
    // Act
    setChatRequestState(badge, "succeeded");
    // Assert
    expect([status.dataset.routeState, status.dataset.healthState]).toEqual([
      "configured",
      undefined,
    ]);
  });
});

describe("app pages the assistant opens", () => {
  it("allows same-site app pages and still refuses everything else", () => {
    // Arrange
    const origin = "https://scitex.ai";
    // Act
    const results = [
      parentNavigationPath("/apps/live-paper/?project=u%2Fp", origin),
      parentNavigationPath("https://evil.example/apps/x", origin),
      parentNavigationPath("/accounts/settings/account/delete/", origin),
      isAppPagePath("/apps/writer/"),
      isAppPagePath("/accounts/"),
    ];
    // Assert
    expect(results).toEqual(["/apps/live-paper/?project=u%2Fp", null, null, true, false]);
  });
});
