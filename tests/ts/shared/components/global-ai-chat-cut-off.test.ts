/**
 * An answer that ended at the AI's output limit (2026-12-23: 29 of 130 were cut
 * off unsaid, 6 showed nothing): the pane says so beside the answer, keeps the
 * line across a reload, never sends it as the AI's words, and continues only on
 * the user's click.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AIPanelChatMode } from "@/components/_global-ai-chat/chat-mode";
import { collectHistory } from "@/components/_global-ai-chat/embed-conversation";
import { SessionsPanel } from "@/components/_global-ai-chat/sessions-panel";
import type { SessionMessage } from "@/components/_global-ai-chat/session-types";

const LINE = "答えが長くなりすぎて、途中で止まりました。";
const PROMPT = "続きを書いてください。";
const CUT = {
  type: "cut_off",
  visible: true,
  text: LINE,
  continue_label: "続きを書く",
  continue_prompt: PROMPT,
};
const NOTHING = { type: "cut_off", visible: false, text: `${LINE}質問を短く分けて` };
const SCOPE = JSON.stringify(["qwen", "demo/seri"]);

function sse(events: object[]): Response {
  const body = events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("");
  return new Response(`${body}data: [DONE]\n\n`);
}

/** The pane over a server that streams *answers* and keeps what is saved. */
function pane(answers: object[][]) {
  const asked: Array<Record<string, unknown>> = [];
  const saved: SessionMessage[] = [];
  vi.stubGlobal("fetch", async (url: string, options?: RequestInit) => {
    const body = options?.body ? JSON.parse(String(options.body)) : {};
    if (url.includes("/messages/add/")) {
      saved.push({ id: saved.length + 1, ...body });
      return new Response("{}");
    }
    if (url.includes("/chat/stream")) {
      asked.push(body);
      return sse(answers.shift() ?? []);
    }
    // One session: an empty list makes the panel create one and ask again.
    const session = { id: 1, title: "t", share_token: "", is_shared: false };
    return new Response(JSON.stringify({ sessions: [session] }));
  });
  const messagesEl = document.createElement("div");
  const inputEl = document.createElement("textarea");
  const modelBadge = document.createElement("span");
  modelBadge.dataset.destinationId = "qwen";
  document.body.append(messagesEl, inputEl);
  const chat = new AIPanelChatMode();
  chat.init({
    messagesEl, inputEl, modelBadge, volBars: [],
    sendBtn: null, speakBtn: null, micBtn: null, sttModelSelect: null,
    imagePreviewEl: null, imageFileInput: null, cameraBtn: null, sketchBtn: null,
  }, {}, false);
  const sessions = new SessionsPanel();
  sessions.currentSessionId = 1;
  chat.setSessionsPanel(sessions);
  const send = async (text: string) => {
    inputEl.value = text;
    await chat.send();
  };
  const shown = () =>
    [...messagesEl.querySelectorAll<HTMLElement>(".stx-shell-ai-msg")].map((el) => [
      el.classList[1],
      el.querySelector(".ai-md-segment")?.textContent?.trim() ??
        el.firstChild?.textContent,
    ]);
  return { chat, messagesEl, send, shown, asked, saved };
}

const button = (el: HTMLElement) => el.querySelector<HTMLButtonElement>("[data-continue]");

beforeEach(() => {
  window.history.replaceState(null, "", "?project=demo%2Fseri");
  const csrf = Object.assign(document.createElement("meta"), {
    name: "csrf-token",
    content: "fixture-only",
  });
  document.head.append(csrf);
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
  localStorage.clear();
  document.head.querySelector('meta[name="csrf-token"]')?.remove();
  document.body.innerHTML = "";
});

describe("an answer that ended at the limit", () => {
  it("has the line under it, not in it", async () => {
    const page = pane([[{ type: "chunk", text: "前半" }, CUT, { type: "done" }]]);
    await page.send("質問");
    expect(page.shown()).toEqual([
      ["user", "質問"],
      ["assistant", "前半"],
      ["note", LINE],
    ]);
  });

  it("is saved with its line after it, as a note", async () => {
    const page = pane([[{ type: "chunk", text: "前半" }, CUT, { type: "done" }]]);
    await page.send("質問");
    expect(page.saved.map((m) => [m.role, m.text])).toEqual([
      ["user", "質問"],
      ["assistant", "前半"],
      ["note", LINE],
    ]);
  });

  it("shows the line again after a reload", async () => {
    const page = pane([[{ type: "chunk", text: "前半" }, CUT, { type: "done" }]]);
    await page.send("質問");
    page.chat.loadSessionMessages(page.saved, 1);
    expect(page.shown().at(-1)).toEqual(["note", LINE]);
  });

  it("never sends the line to the AI", async () => {
    const page = pane([[{ type: "chunk", text: "前半" }, CUT, { type: "done" }], []]);
    await page.send("質問");
    await page.send("次");
    const history = page.asked[1].history as Array<{ text: string }>;
    expect(history.map((turn) => turn.text)).toEqual(["質問", "前半"]);
  });

  it("asks for nothing more by itself", async () => {
    const page = pane([[{ type: "chunk", text: "前半" }, CUT, { type: "done" }]]);
    await page.send("質問");
    expect(page.asked.length).toBe(1);
  });

  it("goes on when the user presses Continue, once", async () => {
    const page = pane([
      [{ type: "chunk", text: "前半" }, CUT, { type: "done" }],
      [{ type: "chunk", text: "後半" }, { type: "done" }],
    ]);
    await page.send("質問");
    button(page.messagesEl)!.click();
    await vi.waitFor(() => expect(page.shown().at(-1)).toEqual(["assistant", "後半"]));
    expect([page.asked.map((b) => b.prompt), button(page.messagesEl)]).toEqual([
      ["質問", PROMPT],
      null,
    ]);
  });
});

describe("an answer that ended before a word could be read", () => {
  it("says so in place of an empty bubble", async () => {
    const page = pane([[NOTHING, { type: "done" }]]);
    await page.send("質問");
    expect([page.shown(), button(page.messagesEl)]).toEqual([
      [["user", "質問"], ["note", NOTHING.text]],
      null,
    ]);
  });

  it("is saved without an empty answer", async () => {
    const page = pane([[NOTHING, { type: "done" }]]);
    await page.send("質問");
    expect(page.saved.map((m) => m.role)).toEqual(["user", "note"]);
  });

  it("keeps the steps that ran", async () => {
    const page = pane([[
      { type: "tool_start", name: "図を作る" },
      { type: "tool_end", name: "図を作る", status: "refused", note: "実行していません" },
      NOTHING,
      { type: "done" },
    ]]);
    await page.send("質問");
    expect(page.messagesEl.querySelector(".stx-shell-ai-tool-tag")?.textContent).toBe(
      "図を作る · 実行していません",
    );
  });
});

describe("a very long answer in the history", () => {
  it("keeps its end when it is the newest one", () => {
    const box = document.createElement("div");
    for (const [role, text] of [["user", "q"], ["assistant", `A${"x".repeat(20000)}Z`]]) {
      const el = document.createElement("div");
      el.className = `stx-shell-ai-msg ${role}`;
      el.dataset.historyScope = SCOPE;
      el.textContent = text;
      box.append(el);
    }
    const sent = collectHistory(box, SCOPE)[1].text;
    expect([sent[0], sent.at(-1), sent.length <= 8000]).toEqual(["A", "Z", true]);
  });
});
