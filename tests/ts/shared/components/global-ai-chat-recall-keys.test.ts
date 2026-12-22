/**
 * Ctrl+P brings back what the user typed before, newest first; Ctrl+N goes
 * forward again to the unfinished text (as in every other SciTeX input).
 */

import { beforeEach, describe, expect, it } from "vitest";

import { AIPanelChatMode } from "@/components/_global-ai-chat/chat-mode";
import { recallStep } from "@/components/_global-ai-chat/history";

function press(chat: AIPanelChatMode, key: string): void {
  chat.navigateHistory(
    recallStep(new KeyboardEvent("keydown", { key, ctrlKey: true }))!,
  );
}

describe("recalling earlier questions in the chat", () => {
  let input: HTMLTextAreaElement;
  let chat: AIPanelChatMode;

  beforeEach(() => {
    input = document.createElement("textarea");
    input.value = "unfinished";
    chat = new AIPanelChatMode();
    Object.assign(chat, { inputEl: input, history: ["newest", "older"] });
  });

  it("goes back with Ctrl+P, newest first", () => {
    const seen = ["p", "p"].map((key) => (press(chat, key), input.value));
    expect(seen).toEqual(["newest", "older"]);
  });

  it("returns to the unfinished text with Ctrl+N", () => {
    press(chat, "p");
    press(chat, "n");
    expect(input.value).toBe("unfinished");
  });

  it("leaves other keys alone", () => {
    const step = recallStep(new KeyboardEvent("keydown", { key: "p" }));
    expect(step).toBeNull();
  });
});
