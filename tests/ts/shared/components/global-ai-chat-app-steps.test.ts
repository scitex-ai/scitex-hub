/**
 * App steps in the assistant pane: each step shows how it ended and links its
 * result, and a delete/overwrite waits for the user's Confirm, which is sent
 * up to the chat with the call's token.
 */

import { describe, expect, it } from "vitest";

import { processStream } from "@/components/_global-ai-chat/stream-handler";
import { onConfirm } from "@/components/_global-ai-chat/message-actions";

function sse(events: object[]): Response {
  const body = events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("");
  return new Response(`${body}data: [DONE]\n\n`);
}

async function render(events: object[]): Promise<HTMLElement> {
  const messagesEl = document.createElement("div");
  const msgEl = document.createElement("div");
  messagesEl.appendChild(msgEl);
  await processStream(sse(events), msgEl, {
    messagesEl,
    modelBadge: null,
    historyScope: "",
    speak: () => undefined,
    autoSpeak: false,
    scrollIfNeeded: () => undefined,
  });
  return msgEl;
}

describe("assistant app steps", () => {
  it("marks each step with its status and links its result page", async () => {
    // Arrange
    const events = [
      { type: "tool_start", name: "Run survey" },
      {
        type: "tool_end",
        name: "Run survey",
        status: "ok",
        duration_ms: 1200,
        url: "/apps/seri/runs/r1/?project=a/b",
      },
      { type: "tool_start", name: "Publish" },
      { type: "tool_end", name: "Publish", status: "failed", duration_ms: 0 },
      { type: "chunk", text: "Done." },
    ];

    // Act
    const msgEl = await render(events);

    // Assert
    const tags = [...msgEl.querySelectorAll<HTMLElement>(".stx-shell-ai-tool-tag")];
    const link = msgEl.querySelector<HTMLAnchorElement>(".stx-shell-ai-msg-open");
    expect([
      tags.map((t) => [t.dataset.status, t.textContent]),
      link?.getAttribute("href"),
    ]).toEqual([
      [
        ["ok", "Run survey · done 1.2 s"],
        ["failed", "Publish · failed"],
      ],
      "/apps/seri/runs/r1/?project=a/b",
    ]);
  });

  it("asks before a destructive step and sends the token on Confirm", async () => {
    // Arrange
    const msgEl = await render([
      { type: "tool_start", name: "Delete a figure" },
      { type: "confirm", token: "tok-123", name: "Delete a figure" },
      {
        type: "tool_end",
        name: "Delete a figure",
        status: "needs_confirmation",
        duration_ms: 0,
      },
    ]);
    const received: string[] = [];
    onConfirm(msgEl.parentElement, ({ token, label }) =>
      received.push(`${token}:${label}`),
    );
    const button = msgEl.querySelector<HTMLButtonElement>(
      ".stx-shell-ai-msg-confirm button",
    );

    // Act
    button?.click();

    // Assert
    expect([received, button?.disabled, button?.dataset.confirmToken]).toEqual([
      ["tok-123:Delete a figure"],
      true,
      "tok-123",
    ]);
  });
});
