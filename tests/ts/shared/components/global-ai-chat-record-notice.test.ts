/** The pane says that the chosen AI records the turn, before anything is sent. */

import { afterEach, describe, expect, it, vi } from "vitest";

import { postChatTurn } from "@/components/_global-ai-chat/chat-request";
import { collectHistory } from "@/components/_global-ai-chat/embed-conversation";
import { keepSource } from "@/components/_global-ai-chat/history-source";
import { loadHistory, pushHistory } from "@/components/_global-ai-chat/history";
import { refreshChatDestination } from "@/components/_global-ai-chat/model-badge";
import { keptUntil } from "@/components/_global-ai-chat/record-notice";
import { loadMessages, saveMessage } from "@/components/_global-ai-chat/storage";
import { processStream } from "@/components/_global-ai-chat/stream-handler";

const NOTICE = "このAIに送った内容と返答はすべて記録され、管理者が閲覧できます。";
const OPEN = { id: "a", provider: "Groq", model: "m", api_base: "https://g/v1", record_notice: "" };
const RECORDED = { id: "b", provider: "Campus", model: "q", api_base: "https://t/v1", record_notice: NOTICE, record_days: 30 };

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

/** An answer's bubble: rendered text and a step tag, not what the AI wrote. */
function answerBubble(): HTMLElement {
  const box = document.createElement("div");
  const el = document.createElement("div");
  el.className = "stx-shell-ai-msg assistant";
  el.dataset.historyScope = JSON.stringify(["b", null]);
  el.textContent = "Bold answer. Plot ok 2.1 s";
  keepSource(el, "**Bold** answer.\n");
  box.appendChild(el);
  return box;
}

describe("the conversation sent again", () => {
  const scope = JSON.stringify(["b", null]);

  it("goes to a recording AI in its original words", () => {
    // Arrange
    const box = answerBubble();
    // Act
    const turns = collectHistory(box, scope, true);
    // Assert
    expect(turns).toEqual([{ role: "assistant", text: "**Bold** answer." }]);
  });

  it("goes to any other AI as before", () => {
    // Arrange
    const box = answerBubble();
    // Act
    const turns = collectHistory(box, scope);
    // Assert
    expect(turns[0].text).toBe("Bold answer. Plot ok 2.1 s");
  });

  it("names the shown form of a prompt with attached files", async () => {
    // Arrange
    const sent = await pane([RECORDED]);
    // Act
    await postChatTurn({
      prompt: "hi - /d/a.csv", shownPrompt: "hi a.csv",
      destinationId: "b", context: {}, history: [], images: [],
    });
    // Assert
    expect(sent[0].shown_prompt).toBe("hi a.csv");
  });
});

describe("messages kept in the browser", () => {
  const DAY = 86_400_000;

  it("end with the recording AI's period", async () => {
    // Arrange
    await pane([RECORDED]);
    // Act
    const until = keptUntil(1000);
    // Assert
    expect(until).toBe(1000 + 30 * DAY);
  });

  it("have no end with any other AI", async () => {
    // Arrange
    await pane([OPEN]);
    // Act
    const until = keptUntil(1000);
    // Assert
    expect(until).toBeUndefined();
  });

  it("are dropped after the period, the others stay", () => {
    // Arrange
    saveMessage({ role: "user", text: "recorded", keptUntil: Date.now() + DAY });
    saveMessage({ role: "user", text: "ordinary" });
    // Act
    const left = loadMessages(Date.now() + 2 * DAY).map((m) => m.text);
    // Assert
    expect([left, loadMessages().map((m) => m.text)]).toEqual([["ordinary"], ["ordinary"]]);
  });

  it("do not include a recorded prompt in the stored prompt list", () => {
    // Arrange
    const page = pushHistory([], "to the recording AI", false);
    // Act
    pushHistory(page, "to another AI");
    // Assert
    expect(loadHistory()).toEqual(["to another AI"]);
  });
});

describe("earlier messages that were not sent", () => {
  it("are mentioned in one line before the answer", async () => {
    // Arrange
    const text = "この会話の以前のメッセージは送信していません。";
    const event = JSON.stringify({ type: "history_left_out", text });
    const box = document.createElement("div");
    const answer = document.createElement("div");
    box.appendChild(answer);
    // Act
    await processStream(new Response(`data: ${event}\n\ndata: [DONE]\n\n`), answer, {
      messagesEl: box, modelBadge: null, historyScope: "", speak: () => undefined, autoSpeak: false,
    });
    // Assert
    expect(box.firstElementChild?.textContent).toBe(text);
  });
});

describe("an account with no AI", () => {
  it.each(["approval_required", "configuration"])("is told why in the pane (%s)", async (category) => {
    // Arrange
    document.body.innerHTML = `<div data-ai-status><span id="badge"></span></div>`;
    const body = { success: false, category, message: "承認が必要です。" };
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body))));
    // Act
    await refreshChatDestination(document.getElementById("badge"));
    // Assert
    expect(document.querySelector("[data-ai-access-notice]")?.textContent).toBe("承認が必要です。");
  });
});
