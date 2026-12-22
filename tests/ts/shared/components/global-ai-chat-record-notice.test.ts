/** The pane says that the chosen AI records the turn, before anything is sent. */

import { afterEach, describe, expect, it, vi } from "vitest";

import { postChatTurn } from "@/components/_global-ai-chat/chat-request";
import { refreshChatDestination } from "@/components/_global-ai-chat/model-badge";

const NOTICE = "このAIに送った内容と返答はすべて記録され、管理者が閲覧できます。";
const OPEN = { id: "a", provider: "Groq", model: "m", api_base: "https://g/v1", record_notice: "" };
const RECORDED = { id: "b", provider: "Campus", model: "q", api_base: "https://t/v1", record_notice: NOTICE };

/** The pane's status line, its destinations loaded; the request bodies sent. */
async function pane(rows: object[]): Promise<Record<string, unknown>[]> {
  document.body.innerHTML = `
    <div data-ai-status><select data-ai-destination-select></select><span id="badge"></span></div>`;
  const sent: Record<string, unknown>[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (_url: string, init?: RequestInit) => {
      if (init?.method === "POST") sent.push(JSON.parse(String(init.body)));
      return new Response(JSON.stringify({ destination: rows[0], destinations: rows }));
    }),
  );
  await refreshChatDestination(document.getElementById("badge"));
  return sent;
}

function notice(): string | undefined {
  return document.querySelector("[data-ai-record-notice]")?.textContent ?? undefined;
}

function choose(id: string): void {
  const select = document.querySelector("select") as HTMLSelectElement;
  select.value = id;
  select.dispatchEvent(new Event("change"));
}

function send(): Promise<Response> {
  return postChatTurn({ prompt: "hi", destinationId: "b", context: {}, history: [], images: [] });
}

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
  document.body.innerHTML = "";
});

describe("the record notice", () => {
  it("shows the server's sentence for a recording destination", async () => {
    // Arrange
    const rows = [RECORDED];
    // Act
    await pane(rows);
    // Assert
    expect(notice()).toBe(NOTICE);
  });

  it("appears when the user switches to a recording destination", async () => {
    // Arrange
    await pane([OPEN, RECORDED]);
    // Act
    choose("b");
    // Assert
    expect(notice()).toBe(NOTICE);
  });

  it("goes away when the user switches back", async () => {
    // Arrange
    await pane([RECORDED, OPEN]);
    // Act
    choose("a");
    // Assert
    expect(notice()).toBeUndefined();
  });

  it("is reported with the request once shown", async () => {
    // Arrange
    const sent = await pane([RECORDED]);
    // Act
    await send();
    // Assert
    expect(sent[0].record_notice_shown).toBe(true);
  });

  it("is not claimed when it was not shown", async () => {
    // Arrange
    const sent = await pane([OPEN]);
    // Act
    await send();
    // Assert
    expect("record_notice_shown" in sent[0]).toBe(false);
  });
});
