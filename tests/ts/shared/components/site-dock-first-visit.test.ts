/** The agent panel starts open for signed-in users, until they close it. */

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { PANEL_STATE_KEY, opensOnFirstVisit } from "@/components/_site-dock/agent-panel-state";
import { initChatPanel } from "@/components/_site-dock/chat-panel";

function page(path: string, width: number, signedIn = true): HTMLElement {
  window.history.replaceState(null, "", path);
  Object.defineProperty(window, "innerWidth", { value: width, configurable: true });
  document.body.innerHTML = `
    <nav id="dock"><button data-dock-chat-toggle></button></nav>
    <button data-dock-chat-launcher></button>
    <section data-dock-chat-panel ${signedIn ? "data-first-open" : ""} hidden>
      <button data-dock-chat-minimize></button>
      <iframe data-dock-chat-frame></iframe>
    </section>`;
  initChatPanel(document.getElementById("dock")!);
  return document.querySelector<HTMLElement>("[data-dock-chat-panel]")!;
}

beforeEach(() => localStorage.clear());
afterEach(() => {
  localStorage.clear();
  document.body.innerHTML = "";
  window.history.replaceState(null, "", "/");
});

describe("the agent panel on a first visit", () => {
  it.each([
    [null, true, true],
    [null, false, false],
    ['{"open":false}', true, false],
    ["", true, false],
  ])("saved %s, signed in %s: %s", (raw, signedIn, opens) => {
    // Act
    const answer = opensOnFirstVisit(raw, signedIn);
    // Assert
    expect(answer).toBe(opens);
  });

  it("stays closed for a visitor who is not signed in", () => {
    // Act
    const panel = page("/apps/seri/", 1440, false);
    // Assert
    expect(panel.hidden).toBe(true);
  });

  it("opens on a phone as the lower sheet", () => {
    // Act
    const panel = page("/apps/seri/", 390);
    // Assert
    expect([panel.hidden, JSON.parse(localStorage.getItem(PANEL_STATE_KEY)!).sheet]).toEqual([
      false,
      "peek",
    ]);
  });

  it("loads the chat without a click", () => {
    // Act
    const panel = page("/apps/seri/", 1440);
    // Assert
    expect([panel.hidden, panel.querySelector("iframe")!.src.includes("/chat/?embed=1")]).toEqual([
      false,
      true,
    ]);
  });

  it("stays closed on the next page once the user has closed it", () => {
    // Arrange
    page("/apps/seri/", 1440).querySelector<HTMLElement>("[data-dock-chat-minimize]")!.click();
    // Act
    const panel = page("/apps/writer/", 1440);
    // Assert
    expect([panel.hidden, JSON.parse(localStorage.getItem(PANEL_STATE_KEY)!).open]).toEqual([
      true,
      false,
    ]);
  });
});
