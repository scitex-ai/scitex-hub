/**
 * The model/project change line shows once per actual change. A failed send
 * (operator, 2026-12-17: two 「もしもし」 redirected to the login page each got
 * the line again) neither repeats it nor counts as a change.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { changeNote, isWithheld } from "@/components/_global-ai-chat/change-note";
import { collectHistory } from "@/components/_global-ai-chat/embed-conversation";
import { AIPanelChatMode } from "@/components/_global-ai-chat/chat-mode";
import { THREE, forgetPageLevels, statePageLevels } from "../grade-levels-page";

function answered(box: HTMLElement, destination: string, project: string): void {
  for (const [cls, text] of [["user", "q"], ["assistant", "a"]]) {
    const el = document.createElement("div");
    el.className = `stx-shell-ai-msg ${cls}`;
    el.textContent = text;
    el.dataset.historyScope = JSON.stringify([destination, project]);
    box.appendChild(el);
  }
}

beforeEach(() => statePageLevels(THREE, "internal"));

afterEach(() => {
  forgetPageLevels();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
  localStorage.clear();
  document.head.querySelector('meta[name="csrf-token"]')?.remove();
});

describe("the change line", () => {
  it("is decided against the newest answered turn, once per scope", () => {
    // Arrange
    const box = document.createElement("div");
    answered(box, "groq", "demo/seri");
    const switched = JSON.stringify(["tsubame", "demo/seri"]);

    // Act
    const verdicts = [
      changeNote(box, "groq", "demo/seri", 2, null),
      changeNote(box, "tsubame", "demo/seri", 2, null),
      changeNote(box, "tsubame", "demo/seri", 2, switched),
      changeNote(box, "groq", "demo/other", 0, null),
      changeNote(document.createElement("div"), "groq", "demo/seri", 0, null),
    ].map((n) => [n.modelSwitched, n.text]);

    // Assert
    expect(verdicts).toEqual([
      [false, null],
      [true, "Switched the AI model to tsubame (the conversation continues)."],
      [true, null],
      [false, "The project changed, so a new conversation starts here."],
      [false, null],
    ]);
  });

  it("says so when the new AI may receive less than the one before", () => {
    // Arrange: an in-house AI and an outside one.
    const box = document.createElement("div");
    answered(box, "inside", "demo/seri");
    const select = document.createElement("select");
    select.setAttribute("data-ai-destination-select", "");
    for (const [id, clearance] of [["inside", "confidential"], ["outside", "public"]]) {
      const option = document.createElement("option");
      option.value = id;
      option.dataset.clearance = clearance;
      select.append(option);
    }
    document.body.append(select);
    const history = collectHistory(box, JSON.stringify(["outside", "demo/seri"]));

    // Act
    const verdicts = ["outside", "inside"].map((id) => isWithheld(history, id));
    const note = changeNote(box, "outside", "demo/seri", history.length, null, true);
    select.remove();

    // Assert
    expect([verdicts, note.text]).toEqual([
      [true, false],
      "Switched the AI model to outside. It may receive less than the AI before, so the earlier messages are not passed on.",
    ]);
  });

  it("is not shown again when the send failed and the user sends again", async () => {
    // Arrange: a turn answered on groq, then two sends on tsubame that fail
    // (a redirect to the login page).
    const fetch = vi.fn(
      async (_url: string, _options: RequestInit) =>
        ({ ok: false, status: 0, type: "opaqueredirect", body: null, headers: new Headers() }) as unknown as Response,
    );
    vi.stubGlobal("fetch", fetch);
    window.history.replaceState(null, "", "?project=demo%2Fseri");
    const messagesEl = document.createElement("div");
    const inputEl = document.createElement("textarea");
    const modelBadge = document.createElement("span");
    modelBadge.dataset.destinationId = "tsubame";
    const csrf = Object.assign(document.createElement("meta"), { name: "csrf-token", content: "fixture-only" });
    document.head.append(csrf);
    const panel = new AIPanelChatMode();
    panel.init({
      messagesEl, inputEl, modelBadge, volBars: [],
      sendBtn: null, speakBtn: null, micBtn: null, sttModelSelect: null,
      imagePreviewEl: null, imageFileInput: null, cameraBtn: null, sketchBtn: null,
    }, {}, false);
    answered(messagesEl, "groq", "demo/seri");

    // Act
    inputEl.value = "もしもし";
    await panel.send();
    inputEl.value = "もしもし";
    await panel.send();

    // Assert: one change line, two lost-login lines, the switch sent both times.
    const bodies = fetch.mock.calls.map((call) => JSON.parse(String(call[1].body)));
    expect([
      messagesEl.querySelectorAll(".stx-shell-ai-msg.note").length,
      messagesEl.querySelectorAll('.stx-shell-ai-msg.error[data-signed-out="1"]').length,
      bodies.map((b) => b.model_switched),
    ]).toEqual([1, 2, [true, true]]);
  });

  it("is saved with the conversation and drawn again after a reload, never sent as history", () => {
    // Arrange
    const messagesEl = document.createElement("div");
    const panel = new AIPanelChatMode();
    panel.init({
      messagesEl, inputEl: document.createElement("textarea"), modelBadge: null, volBars: [],
      sendBtn: null, speakBtn: null, micBtn: null, sttModelSelect: null,
      imagePreviewEl: null, imageFileInput: null, cameraBtn: null, sketchBtn: null,
    }, {}, false);
    const scope = JSON.stringify(["groq", "demo/seri"]);

    // Act
    panel.loadSessionMessages([
      { id: 1, role: "user", text: "q", history_scope: scope, tools_used: [], media: [] },
      { id: 2, role: "assistant", text: "a", history_scope: scope, tools_used: [], media: [] },
      { id: 3, role: "note", text: "AI モデルを Qwen4 · TSUBAME に切り替えました（会話は続いています）", tools_used: [], media: [] },
    ], 1);

    // Assert
    const note = messagesEl.querySelector(".stx-shell-ai-msg.note");
    expect([
      note?.textContent,
      note?.getAttribute("role"),
      collectHistory(messagesEl, JSON.stringify(["tsubame", "demo/seri"])).map((t) => t.text),
    ]).toEqual([
      "AI モデルを Qwen4 · TSUBAME に切り替えました（会話は続いています）",
      "status",
      ["q", "a"],
    ]);
  });
});
