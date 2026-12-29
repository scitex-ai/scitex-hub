/**
 * Tests for static/shared/ts/utils/main.ts
 */

import { describe, it, expect, beforeAll, beforeEach } from "vitest";

describe("Alt+F (go to the profile page)", () => {
  beforeAll(async () => {
    await import("../../../../static/shared/ts/utils/main");
  });

  beforeEach(() => {
    document.body.innerHTML = "";
    document.body.dataset.currentUsername = "someone";
  });

  function pressAltF(html: string): KeyboardEvent {
    document.body.innerHTML = html;
    const target = document.querySelector<HTMLElement>("[data-focus]");
    target?.focus();
    const event = new KeyboardEvent("keydown", {
      key: "f",
      altKey: true,
      bubbles: true,
      cancelable: true,
    });
    (target ?? document.body).dispatchEvent(event);
    return event;
  }

  it("is taken by the hub when nothing is being typed in", () => {
    expect(pressAltF("").defaultPrevented).toBe(true);
  });

  it.each([
    ["an input", "<input data-focus>"],
    ["a textarea", "<textarea data-focus></textarea>"],
    ["an editable block", '<div contenteditable="true" tabindex="0" data-focus></div>'],
    ["Monaco", '<div class="monaco-editor"><textarea data-focus></textarea></div>'],
    ["CodeMirror 6", '<div class="cm-editor"><div tabindex="0" data-focus></div></div>'],
    ["CodeMirror 5", '<div class="CodeMirror"><textarea data-focus></textarea></div>'],
    ["a terminal", '<div class="xterm"><textarea data-focus></textarea></div>'],
  ])("is left alone in %s", (_name, html) => {
    expect(pressAltF(html).defaultPrevented).toBe(false);
  });
});
