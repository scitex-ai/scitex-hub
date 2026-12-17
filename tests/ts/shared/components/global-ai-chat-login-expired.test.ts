/**
 * A chat request that finds the user logged out (redirect to login, 401, or a
 * non-JSON 403) shows one line in the page's language with a Reload button,
 * never silence (operator, 2026-12-17: 「もしもし」 got no answer after a 302).
 */

import { afterEach, describe, expect, it, vi } from "vitest";

import {
  isSignedOut,
  renderRequestError,
  renderSignedOut,
} from "@/components/_global-ai-chat/request-error";
import { postChatTurn } from "@/components/_global-ai-chat/chat-request";

const JA =
  '<body><span hidden data-ai-login-expired data-reload-label="再読み込み">' +
  "ログインが切れました。再読み込みしてログインしてください</span></body>";

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("a lost login in the chat pane", () => {
  it("is recognised from a redirect, 401 and a non-JSON 403 only", () => {
    // Arrange
    const redirect = { type: "opaqueredirect", status: 0, headers: new Headers() } as unknown as Response;
    const followed = {
      type: "basic", status: 200, redirected: true,
      url: "https://scitex.ai/auth/login/?next=/apps/llm/api/chat/stream/",
      headers: new Headers({ "Content-Type": "text/html" }),
    } as unknown as Response;
    const unauthorized = new Response("", { status: 401 });
    const csrfPage = new Response("<html>", { status: 403, headers: { "Content-Type": "text/html" } });
    const refusal = new Response("{}", { status: 403, headers: { "Content-Type": "application/json" } });
    const busy = new Response("{}", { status: 429, headers: { "Content-Type": "application/json" } });

    // Act
    const verdicts = [redirect, followed, unauthorized, csrfPage, refusal, busy].map(isSignedOut);

    // Assert
    expect(verdicts).toEqual([true, true, true, true, false, false]);
  });

  it("shows the page's sentence with a Reload button that reloads", () => {
    // Arrange
    const doc = new DOMParser().parseFromString(JA, "text/html");
    const errEl = document.createElement("div");
    const reload = vi.fn();

    // Act
    renderSignedOut(errEl, doc, reload);
    errEl.querySelector("button")?.click();

    // Assert
    expect([errEl.textContent, errEl.dataset.signedOut, reload.mock.calls.length]).toEqual([
      "ログインが切れました。再読み込みしてログインしてください 再読み込み",
      "1",
      1,
    ]);
  });

  it("is written into the error bubble instead of the endpoint's error text", async () => {
    // Arrange
    document.body.innerHTML = JA.replace(/^<body>|<\/body>$/g, "");
    const errEl = document.createElement("div");

    // Act
    await renderRequestError(errEl, new Response("", { status: 401 }));

    // Assert
    expect(errEl.textContent?.startsWith("ログインが切れました")).toBe(true);
  });

  it("is not followed: the chat request keeps a redirect as a redirect", async () => {
    // Arrange
    const fetch = vi.fn(async (_url: string, _options: RequestInit) => new Response("{}"));
    vi.stubGlobal("fetch", fetch);

    // Act
    await postChatTurn({ prompt: "もしもし", destinationId: "d", context: {}, history: [], images: [] });

    // Assert
    expect(fetch.mock.calls[0][1].redirect).toBe("manual");
  });
});
