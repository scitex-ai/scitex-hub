/**
 * The chat's fixed 「ここでできること」 tab (operator 2026-12-22): it shows the
 * page's list in place of the conversation; a conversation tab, "+", the tab
 * again or a new message brings the conversation back; an action asks its
 * question as on the welcome screen.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { initCapabilitiesTab } from "@/components/_global-ai-chat/capabilities-tab";

/** The markup of workspace_ai_pane.html's tab row, list and messages. */
function pane(): void {
  document.body.innerHTML = `
    <div id="pane-chat">
      <div class="stx-shell-ai-sessions-bar">
        <button class="stx-shell-ai-new-chat"><i class="fas fa-plus"></i></button>
        <button type="button" class="stx-shell-ai-capabilities-tab"
                data-capabilities-tab role="tab" aria-selected="false">
          <i class="fas fa-lightbulb"></i>
          <span class="stx-shell-ai-capabilities-tab-title">ここでできること</span>
        </button>
        <div id="stx-shell-ai-sessions-list" class="stx-shell-ai-sessions-list">
          <div class="stx-shell-ai-session-item active" data-session-id="7">
            <span class="stx-shell-ai-session-title">seri-handwritten-1221</span>
            <button class="stx-shell-ai-session-del"><i class="fas fa-times"></i></button>
          </div>
        </div>
      </div>
      <div id="stx-shell-ai-capabilities" data-capabilities-panel role="tabpanel" hidden>
        <section class="page-capabilities" data-page-capabilities>
          <ul class="page-capabilities-list">
            <li><button type="button" class="page-capabilities-item"
                        data-capability-prompt="How do I compile the manuscript?">
              <span class="page-capabilities-item-title">Compile</span>
            </button></li>
          </ul>
        </section>
      </div>
      <div id="stx-shell-ai-messages">
        <div class="stx-shell-ai-msg user">hello</div>
      </div>
      <textarea id="stx-shell-ai-input"></textarea>
      <button id="stx-shell-ai-send"></button>
    </div>`;
}

function el(selector: string): HTMLElement {
  const found = document.querySelector<HTMLElement>(selector);
  if (!found) throw new Error(`missing ${selector}`);
  return found;
}

/** What is on screen: the list, the conversation, and the tab's state. */
function screen(): [boolean, boolean, string | null] {
  return [
    !el("[data-capabilities-panel]").hidden,
    !el("#stx-shell-ai-messages").hidden,
    el("[data-capabilities-tab]").getAttribute("aria-selected"),
  ];
}

describe("What can I do here? tab", () => {
  beforeEach(pane);
  afterEach(() => {
    vi.useRealTimers();
    document.body.innerHTML = "";
  });

  it("starts on the conversation", () => {
    initCapabilitiesTab();
    expect(screen()).toEqual([false, true, "false"]);
  });

  it("shows the list when clicked, and the conversation tab brings it back", () => {
    initCapabilitiesTab();
    el("[data-capabilities-tab] .stx-shell-ai-capabilities-tab-title").click();
    const opened = screen();
    el(".stx-shell-ai-session-title").click();
    expect([opened, screen()]).toEqual([
      [true, false, "true"],
      [false, true, "false"],
    ]);
  });

  it("returns to the empty conversation from its own New chat tab", () => {
    // Arrange: no conversation yet; the list draws the tab itself (CSS).
    el("#stx-shell-ai-sessions-list").replaceChildren();
    initCapabilitiesTab();
    el("[data-capabilities-tab]").click();
    // Act
    el("#stx-shell-ai-sessions-list").click();
    // Assert
    expect(screen()).toEqual([false, true, "false"]);
  });

  it("marks the bar so the conversation chip does not look active", () => {
    initCapabilitiesTab();
    el("[data-capabilities-tab]").click();
    expect(
      el(".stx-shell-ai-sessions-bar").classList.contains("capabilities-open"),
    ).toBe(true);
  });

  it("returns to the conversation on + and on a second click of the tab", () => {
    initCapabilitiesTab();
    el("[data-capabilities-tab]").click();
    el(".stx-shell-ai-new-chat").click();
    const afterNew = screen();
    el("[data-capabilities-tab]").click();
    el("[data-capabilities-tab]").click();
    expect([afterNew, screen()]).toEqual([
      [false, true, "false"],
      [false, true, "false"],
    ]);
  });

  it("an action asks its question and shows the conversation", () => {
    vi.useFakeTimers();
    const sent: string[] = [];
    el("#stx-shell-ai-send").addEventListener("click", () =>
      sent.push((el("#stx-shell-ai-input") as HTMLTextAreaElement).value),
    );
    initCapabilitiesTab();
    el("[data-capabilities-tab]").click();
    el(".page-capabilities-item-title").click();
    vi.advanceTimersByTime(150);
    expect([sent, screen()]).toEqual([
      ["How do I compile the manuscript?"],
      [false, true, "false"],
    ]);
  });

  it("a new message while the list is open shows the conversation", async () => {
    initCapabilitiesTab();
    el("[data-capabilities-tab]").click();
    const msg = document.createElement("div");
    msg.className = "stx-shell-ai-msg assistant";
    el("#stx-shell-ai-messages").appendChild(msg);
    await Promise.resolve();
    expect(screen()).toEqual([false, true, "false"]);
  });

  it("does nothing on a pane without the tab", () => {
    document.body.innerHTML = "<div></div>";
    expect(initCapabilitiesTab()).toBeNull();
  });
});
