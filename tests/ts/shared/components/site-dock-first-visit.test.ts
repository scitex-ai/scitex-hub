/** The agent panel opens by itself once, where it is useful and fits. */

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { PANEL_STATE_KEY, opensOnFirstVisit } from "@/components/_site-dock/agent-panel-state";
import { initChatPanel } from "@/components/_site-dock/chat-panel";

function page(path: string, width: number, firstOpen = "/apps/"): HTMLElement {
  window.history.replaceState(null, "", path);
  Object.defineProperty(window, "innerWidth", { value: width, configurable: true });
  document.body.innerHTML = `
    <nav id="dock"><button data-dock-chat-toggle></button></nav>
    <button data-dock-chat-launcher></button>
    <section data-dock-chat-panel data-first-open="${firstOpen}" hidden>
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
    [null, "/apps/", "/apps/seri/", 1440, true],
    [null, "/apps/", "/apps/seri/", 800, false], // it would cover the page
    [null, "/apps/", "/pricing/", 1440, false],
    [null, undefined, "/apps/seri/", 1440, false], // signed out
    ['{"open":false}', "/apps/", "/apps/seri/", 1440, false],
  ])("saved %s, first-open %s, page %s, width %i: %s", (raw, first, path, width, opens) => {
    // Act
    const answer = opensOnFirstVisit(raw, first, path, width);
    // Assert
    expect(answer).toBe(opens);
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
