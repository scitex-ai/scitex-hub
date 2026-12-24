/**
 * What the free AI does well is one small line after the answer, never a part
 * of it; and when the AI service fails, the steps that ran stay on the screen.
 */

import { describe, expect, it } from "vitest";

import { collectHistory } from "@/components/_global-ai-chat/embed-conversation";
import { HINT_CLASS } from "@/components/_global-ai-chat/hint-note";
import { processStream } from "@/components/_global-ai-chat/stream-handler";

// The page loads marked.js by itself; here only its links are needed.
Object.assign(globalThis, {
  marked: {
    use: () => undefined,
    parse: (text: string) => text.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2">$1</a>'),
  },
});

const SCOPE = JSON.stringify(["d1", "lab"]);

function answerTo(events: object[]) {
  const messagesEl = document.createElement("div");
  const msgEl = document.createElement("div");
  msgEl.className = "stx-shell-ai-msg assistant";
  msgEl.dataset.historyScope = SCOPE;
  messagesEl.appendChild(msgEl);
  document.body.appendChild(messagesEl);
  const body = events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("");
  const done = processStream(new Response(`${body}data: [DONE]\n\n`), msgEl, {
    messagesEl,
    modelBadge: null,
    historyScope: SCOPE,
    speak: () => undefined,
    autoSpeak: false,
    scrollIfNeeded: () => undefined,
  });
  return { messagesEl, msgEl, done };
}

describe("the line about what this AI does well", () => {
  it("stands after the answer with its link, and is not sent back", async () => {
    // Arrange
    const { messagesEl, done } = answerTo([
      { type: "chunk", text: "The mean is 589.1." },
      { type: "hint", text: "Four things. [Your own key](/ai-setup/)" },
      { type: "done" },
    ]);

    // Act
    await done;

    // Assert
    const hint = messagesEl.querySelector<HTMLElement>(`.${HINT_CLASS}`);
    expect([
      hint?.querySelector("a")?.getAttribute("href"),
      collectHistory(messagesEl, SCOPE).map((turn) => turn.text),
    ]).toEqual(["/ai-setup/", ["The mean is 589.1."]]);
  });
});

describe("the free messages left", () => {
  it("are counted down on the page", async () => {
    // Arrange
    const line = document.createElement("div");
    line.dataset.chatAllowance = "true";
    line.innerHTML = '<span class="chat-allowance-count">10 of 10</span>';
    document.body.appendChild(line);
    const { done } = answerTo([
      { type: "chunk", text: "Done." },
      { type: "allowance", remaining: 9, text: "9 of 10" },
    ]);

    // Act
    await done;

    // Assert
    expect([line.textContent, line.dataset.remaining]).toEqual(["9 of 10", "9"]);
  });
});

describe("a failure after a step", () => {
  it("leaves the step on the screen", async () => {
    // Arrange
    const { messagesEl, msgEl, done } = answerTo([
      { type: "tool_start", name: "Compare the groups" },
      { type: "tool_end", name: "Compare the groups", status: "ok", duration_ms: 10 },
      { type: "error", error: "busy", message: "The AI service is busy." },
    ]);

    // Act
    await done;

    // Assert
    expect([
      messagesEl.contains(msgEl),
      msgEl.textContent?.includes("Compare the groups"),
      messagesEl.querySelector(".error")?.textContent,
    ]).toEqual([true, true, "The AI service is busy."]);
  });

  it("removes the empty bubble when nothing ran", async () => {
    // Arrange
    const { messagesEl, msgEl, done } = answerTo([
      { type: "error", error: "busy", message: "The AI service is busy." },
    ]);

    // Act
    await done;

    // Assert
    expect(messagesEl.contains(msgEl)).toBe(false);
  });
});
