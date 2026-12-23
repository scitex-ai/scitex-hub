/**
 * A streamed reply the server takes back (``replace``): its words leave the
 * screen, and neither the saved message nor the next turn's history has them.
 */

import { describe, expect, it, vi } from "vitest";

import { collectHistory } from "@/components/_global-ai-chat/embed-conversation";
import { processStream } from "@/components/_global-ai-chat/stream-handler";
import { loadMessages } from "@/components/_global-ai-chat/storage";

const LINE = "The numbers in this reply were not read from the material.";
const SCOPE = JSON.stringify(["d1", "lab"]);

/** The stream, with a pause long enough for the words to be on the screen. */
function slowly(first: object[], then: object[]): Response {
  const encode = (events: object[], end = "") =>
    new TextEncoder().encode(
      events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("") + end,
    );
  return new Response(
    new ReadableStream({
      async start(controller) {
        controller.enqueue(encode(first));
        await vi.waitFor(() => {
          if (!document.body.textContent?.includes("1.20")) throw new Error("not yet");
        });
        controller.enqueue(encode(then, "data: [DONE]\n\n"));
        controller.close();
      },
    }),
  );
}

describe("a streamed reply that is taken back", () => {
  it("is replaced on the screen, in the saved message and in the history", async () => {
    // Arrange
    const messagesEl = document.createElement("div");
    const msgEl = document.createElement("div");
    msgEl.className = "stx-shell-ai-msg assistant";
    msgEl.dataset.historyScope = SCOPE;
    messagesEl.appendChild(msgEl);
    document.body.appendChild(messagesEl);

    // Act
    const { answer } = await processStream(
      slowly(
        [{ type: "chunk", text: "August: 1.20" }],
        [{ type: "replace", text: LINE }, { type: "done" }],
      ),
      msgEl,
      {
        messagesEl,
        modelBadge: null,
        historyScope: SCOPE,
        speak: () => undefined,
        autoSpeak: false,
        scrollIfNeeded: () => undefined,
      },
    );

    // Assert
    expect([
      msgEl.textContent?.trim(),
      answer,
      loadMessages().at(-1)?.text,
      collectHistory(messagesEl, SCOPE).map((turn) => turn.text),
    ]).toEqual([LINE, LINE, LINE, [LINE]]);
  });
});
