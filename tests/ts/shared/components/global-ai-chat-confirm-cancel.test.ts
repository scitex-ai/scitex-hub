/**
 * The confirm card's way out (dev 2026-12-22: a SERI set-grade card had only
 * 「実行」, so the user could only leave it). The card shows Run and Cancel;
 * Cancel declines the stored call on the server, and the card then says it
 * was cancelled with both buttons disabled. Nothing is sent as a chat turn.
 */

import { afterEach, describe, expect, it, vi } from "vitest";

import { processStream } from "@/components/_global-ai-chat/stream-handler";
import {
  DECLINED_EVENT,
  type DeclinedDetail,
  type ResendDetail,
  onResend,
} from "@/components/_global-ai-chat/message-actions";

const TOKEN = "t".repeat(32);

function sse(events: object[]): Response {
  const body = events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("");
  return new Response(`${body}data: [DONE]\n\n`);
}

async function renderCard(): Promise<{ messagesEl: HTMLElement; box: HTMLElement }> {
  const messagesEl = document.createElement("div");
  const msgEl = document.createElement("div");
  messagesEl.appendChild(msgEl);
  document.body.appendChild(messagesEl);
  await processStream(
    sse([
      {
        type: "confirm",
        token: TOKEN,
        name: "扱い区分を変える",
        question: "「扱い区分を変える」で資料の扱い区分（公開・社内・機密）を変えます。実行しますか？",
        button: "実行する：扱い区分を変える",
        cancel: "キャンセル",
      },
    ]),
    msgEl,
    {
      messagesEl,
      modelBadge: null,
      historyScope: "",
      speak: () => undefined,
      autoSpeak: false,
      scrollIfNeeded: () => undefined,
      prompt: "社内にして",
    },
  );
  return { messagesEl, box: msgEl.querySelector<HTMLElement>(".stx-shell-ai-msg-confirm")! };
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("the confirm card can be cancelled", () => {
  it("shows Run and Cancel, in the server's words", async () => {
    // Act
    const { box } = await renderCard();

    // Assert
    expect(
      [...box.querySelectorAll("button")].map((b) => [b.textContent, b.disabled]),
    ).toEqual([
      ["実行する：扱い区分を変える", false],
      ["キャンセル", false],
    ]);
  });

  it("declines the call on the server, says so and disables both buttons", async () => {
    // Arrange
    const fetch = vi.fn(
      async (_url: string, _options: RequestInit) =>
        new Response(
          JSON.stringify({
            data: { declined: true, text: "キャンセルしました。何も実行していません。" },
          }),
        ),
    );
    vi.stubGlobal("fetch", fetch);
    const { messagesEl, box } = await renderCard();
    const resent: ResendDetail[] = [];
    onResend(messagesEl, (detail) => resent.push(detail));
    const declined: DeclinedDetail[] = [];
    messagesEl.addEventListener(DECLINED_EVENT, (e) =>
      declined.push((e as CustomEvent<DeclinedDetail>).detail),
    );

    // Act
    box.querySelector<HTMLButtonElement>(".stx-shell-ai-msg-confirm-cancel")!.click();
    await flush();

    // Assert
    const [url, options] = fetch.mock.calls[0];
    const headers = options.headers as Record<string, string>;
    expect([
      url,
      options.method,
      typeof headers["Idempotency-Key"],
      JSON.parse(String(options.body)),
      box.classList.contains("is-cancelled"),
      box.querySelector(".stx-shell-ai-msg-confirm-status")?.textContent,
      [...box.querySelectorAll("button")].map((b) => b.disabled),
      declined,
      resent,
    ]).toEqual([
      "/api/v1/hub/assistant-confirmations/cancel",
      "POST",
      "string",
      { token: TOKEN },
      true,
      "キャンセルしました。何も実行していません。",
      [true, true],
      [{ declined: true, text: "キャンセルしました。何も実行していません。" }],
      [],
    ]);
  });

  it("says nothing was cancelled when the call no longer waits", async () => {
    // Arrange
    const text = "この操作はもう確認待ちではないため、キャンセルしていません。";
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({
              status: 409,
              code: "hub.confirmation_not_waiting",
              detail: text,
            }),
            { status: 409, headers: { "Content-Type": "application/problem+json" } },
          ),
      ),
    );
    const { box } = await renderCard();

    // Act
    box.querySelector<HTMLButtonElement>(".stx-shell-ai-msg-confirm-cancel")!.click();
    await flush();

    // Assert
    expect([
      box.classList.contains("is-cancelled"),
      box.classList.contains("is-stale"),
      box.querySelector(".stx-shell-ai-msg-confirm-status")?.textContent,
      [...box.querySelectorAll("button")].map((b) => b.disabled),
    ]).toEqual([false, true, text, [true, true]]);
  });
});
