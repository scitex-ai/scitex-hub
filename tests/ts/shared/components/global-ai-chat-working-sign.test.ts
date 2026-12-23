/**
 * working-sign.ts: from sending until the answer is complete, the chat shows
 * that the AI is at work.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { showWorking } from "@/components/_global-ai-chat/working-sign";

let messages: HTMLElement;

beforeEach(() => {
  document.body.innerHTML = `
    <span hidden data-ai-working="作業しています…" data-second="秒"></span>
    <div id="messages"></div>`;
  messages = document.getElementById("messages") as HTMLElement;
});

afterEach(() => vi.useRealTimers());

describe("the sign that the AI is at work", () => {
  it("says it in the page's language and counts the seconds", () => {
    vi.useFakeTimers();
    showWorking(messages);
    vi.advanceTimersByTime(12_000);
    expect(messages.textContent).toBe("作業しています…12 秒");
  });

  it("stays the last line when the answer and its steps are added", () => {
    const sign = showWorking(messages);
    messages.append(document.createElement("article"));
    sign.keepLast();
    expect(messages.lastElementChild?.className).toBe("stx-ai-working");
  });

  it("is gone when the answer is complete", () => {
    const sign = showWorking(messages);
    sign.remove();
    expect(messages.childElementCount).toBe(0);
  });

  it("does not come back once it is gone", () => {
    const sign = showWorking(messages);
    sign.remove();
    sign.keepLast();
    expect(messages.childElementCount).toBe(0);
  });

  it("tells a screen reader the words, not every second", () => {
    showWorking(messages);
    const seconds = messages.querySelector(".stx-ai-working-seconds");
    expect(seconds?.getAttribute("aria-hidden")).toBe("true");
  });
});
