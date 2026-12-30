/**
 * "Can act" / "Conversation only" in the pane's bar: it shows what the server
 * stored, and never "Conversation only" when the server did not say so.
 */

import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ASSISTANT_SETTINGS_URL,
  initChatOnlySwitch,
} from "@/components/_global-ai-chat/chat-only-switch";

/** The account's setting on the server; *broken* answers as a lost connection. */
function serve(account: { chatOnly: boolean; broken?: string[] }) {
  const requests: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      requests.push(`${method} ${url} ${init?.body ?? ""}`.trim());
      if (account.broken?.includes(method)) throw new TypeError("Failed to fetch");
      if (method === "PATCH") {
        account.chatOnly = JSON.parse(String(init?.body)).chat_only;
      }
      return new Response(JSON.stringify({ data: { id: "me", chat_only: account.chatOnly } }));
    }),
  );
  return requests;
}

function openPage(chatOnly: boolean): HTMLButtonElement {
  document.body.innerHTML = `
    <button data-ai-chat-only aria-pressed="${chatOnly}"
      data-label-on="会話のみ" data-label-off="操作可" data-label-unknown="不明"
      data-hint-on="会話だけ" data-hint-off="操作もします" data-hint-unknown="確認できません"
      data-text-failed="保存できませんでした">${chatOnly ? "会話のみ" : "操作可"}</button>`;
  initChatOnlySwitch();
  return document.querySelector("button")!;
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
const shown = (button: HTMLElement) => [
  button.textContent,
  button.getAttribute("aria-pressed"),
  button.title,
];

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("the switch between acting and conversation only", () => {
  it("stores the choice in the account", async () => {
    // Arrange
    const requests = serve({ chatOnly: false });
    const button = openPage(false);
    // Act
    button.click();
    await settle();
    // Assert
    expect(requests).toEqual([`PATCH ${ASSISTANT_SETTINGS_URL} {"chat_only":true}`]);
  });

  it("shows conversation only once the server stored it", async () => {
    // Arrange
    serve({ chatOnly: false });
    const button = openPage(false);
    // Act
    button.click();
    const before = button.textContent;
    await settle();
    // Assert
    expect([before, ...shown(button)]).toEqual(["操作可", "会話のみ", "true", "会話だけ"]);
  });

  it("stays as it was and says so when nothing was stored", async () => {
    // Arrange
    vi.stubGlobal("alert", vi.fn());
    serve({ chatOnly: false, broken: ["PATCH"] });
    const button = openPage(false);
    // Act
    button.click();
    await settle();
    // Assert
    expect([shown(button)[0], vi.mocked(window.alert).mock.calls]).toEqual([
      "操作可",
      [["保存できませんでした"]],
    ]);
  });

  it("does not claim conversation only when the server cannot be asked", async () => {
    // Arrange
    vi.stubGlobal("alert", vi.fn());
    serve({ chatOnly: true, broken: ["PATCH", "GET"] });
    const button = openPage(true);
    // Act
    button.click();
    await settle();
    // Assert
    expect(shown(button)).toEqual(["不明", "mixed", "確認できません"]);
  });

  it("reads the setting again when the user comes back to the page", async () => {
    // Arrange: switched off on another device meanwhile.
    serve({ chatOnly: false });
    const button = openPage(true);
    // Act
    window.dispatchEvent(new Event("focus"));
    await settle();
    // Assert
    expect(shown(button)).toEqual(["操作可", "false", "操作もします"]);
  });
});
