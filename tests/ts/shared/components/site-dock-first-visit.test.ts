/**
 * What a page load does with the agent panel. Beside the page (a wide screen) it
 * starts open for signed-in users, until they close it. Over the page (a phone) it
 * is closed on every page until the person opens it.
 */

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { PANEL_STATE_KEY, opensOnFirstVisit } from "@/components/_site-dock/agent-panel-state";
import { initChatPanel } from "@/components/_site-dock/chat-panel";

const WIDE = 1440;
const PHONE = 390;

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

function press(selector: string): void {
  document.querySelector<HTMLElement>(selector)!.click();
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
    const panel = page("/apps/seri/", WIDE, false);
    // Assert
    expect(panel.hidden).toBe(true);
  });

  it("loads the chat without a click", () => {
    // Act
    const panel = page("/apps/seri/", WIDE);
    // Assert
    expect([panel.hidden, panel.querySelector("iframe")!.src.includes("/chat/?embed=1")]).toEqual([
      false,
      true,
    ]);
  });

  it("stays closed on the next page once the user has closed it", () => {
    // Arrange
    page("/apps/seri/", WIDE).querySelector<HTMLElement>("[data-dock-chat-minimize]")!.click();
    // Act
    const panel = page("/apps/writer/", WIDE);
    // Assert
    expect([panel.hidden, JSON.parse(localStorage.getItem(PANEL_STATE_KEY)!).open]).toEqual([
      true,
      false,
    ]);
  });
});

describe("the agent panel when a page loads on a phone", () => {
  it.each([
    ["nothing saved", null],
    ["left open on a wide screen", '{"open":true,"width":380,"sheet":"peek"}'],
    ["left tall", '{"open":true,"width":380,"sheet":"tall"}'],
  ])("is closed and loads no conversation: %s", (_name, raw) => {
    // Arrange
    if (raw) localStorage.setItem(PANEL_STATE_KEY, raw);
    // Act
    const panel = page("/alice/paper/review/", PHONE);
    // Assert
    expect([panel.hidden, panel.querySelector("iframe")!.hasAttribute("src")]).toEqual([
      true,
      false,
    ]);
  });

  it("is closed again on the page after the one it was opened on", () => {
    // Arrange
    page("/alice/paper/review/", PHONE);
    press("[data-dock-chat-launcher]");
    // Act
    const panel = page("/alice/paper/review/2/", PHONE);
    // Assert
    expect(panel.hidden).toBe(true);
  });

  it.each([
    ["never used", null, "[data-dock-chat-minimize]", false],
    ["open", '{"open":true}', "[data-dock-chat-minimize]", false],
    ["closed", '{"open":false}', "[data-dock-chat-launcher]", true],
  ])("leaves the choice for wide screens alone: %s", (_name, raw, last, hidden) => {
    // Arrange
    if (raw) localStorage.setItem(PANEL_STATE_KEY, raw);
    page("/alice/paper/review/", PHONE);
    press("[data-dock-chat-launcher]");
    press(last);
    // Act
    const panel = page("/alice/paper/review/", WIDE);
    // Assert
    expect(panel.hidden).toBe(hidden);
  });
});
