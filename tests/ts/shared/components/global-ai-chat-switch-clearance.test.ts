/**
 * Switching from an in-house AI to an outside one, as a user does it: ask,
 * choose the other AI, ask again. The page's own template, the real switcher
 * and the real send; only the server is a stand-in.
 */

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AIPanelChatMode } from "@/components/_global-ai-chat/chat-mode";
import { refreshChatDestination } from "@/components/_global-ai-chat/model-badge";
import { THREE, forgetPageLevels, statePageLevels } from "../grade-levels-page";

const TEMPLATE = readFileSync(
  resolve(__dirname, "../../../../templates/chat/partials/assistant_status.html"),
  "utf-8",
)
  .replace(/{% comment %}[\s\S]*?{% endcomment %}/g, "")
  .replace(/{% trans (["'])(.*?)\1 %}/g, "$2")
  .replace(/{{ label }}/g, "%(label)s")
  .replace(/{%.*?%}|{#.*?#}/g, "");

const ROWS = [
  { id: "in", provider: "T", model: "m1", api_base: "https://t/v1", label: "Inside", clearance: "confidential" },
  { id: "out", provider: "G", model: "m2", api_base: "https://g/v1", label: "Outside", clearance: "public" },
  { id: "out2", provider: "H", model: "m3", api_base: "https://h/v1", label: "Outside 2", clearance: "public" },
];

/** What the stand-in was sent, one entry for each question. */
let asked: {
  destination_id: string;
  model_switched?: boolean;
  history: { text: string; destination_id: string; clearance: string }[];
}[] = [];
let messagesEl: HTMLElement;
let ask: (text: string) => Promise<void>;

const notes = (): (string | null)[] =>
  [...messagesEl.querySelectorAll(".stx-shell-ai-msg.note")].map((el) => el.textContent);

function choose(id: string): void {
  const select = document.querySelector<HTMLSelectElement>("[data-ai-destination-select]")!;
  select.value = id;
  select.dispatchEvent(new Event("change"));
}

beforeEach(async () => {
  statePageLevels(THREE, "internal");
  asked = [];
  localStorage.clear();
  window.history.replaceState(null, "", "?project=demo%2Fseri");
  document.head.append(
    Object.assign(document.createElement("meta"), { name: "csrf-token", content: "fixture-only" }),
  );
  document.body.innerHTML = `${TEMPLATE}<div id="messages"></div><textarea></textarea>`;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, options?: RequestInit) => {
      if (!url.includes("/chat/stream/")) {
        return new Response(
          JSON.stringify({ success: true, destination: ROWS[0], destinations: ROWS }),
        );
      }
      asked.push(JSON.parse(String(options?.body)));
      const events = [{ type: "chunk", text: `answer ${asked.length}` }]
        .map((event) => `data: ${JSON.stringify(event)}\n\n`)
        .join("");
      return new Response(`${events}data: [DONE]\n\n`);
    }),
  );
  messagesEl = document.querySelector<HTMLElement>("#messages")!;
  const inputEl = document.querySelector("textarea")!;
  const modelBadge = document.querySelector<HTMLElement>("#stx-shell-ai-model-badge")!;
  const panel = new AIPanelChatMode();
  panel.init(
    {
      messagesEl, inputEl, modelBadge, volBars: [],
      sendBtn: null, speakBtn: null, micBtn: null, sttModelSelect: null,
      imagePreviewEl: null, imageFileInput: null, cameraBtn: null, sketchBtn: null,
    },
    {},
    false,
  );
  await refreshChatDestination(modelBadge);
  ask = async (text) => {
    inputEl.value = text;
    await panel.send();
  };
});

afterEach(() => {
  forgetPageLevels();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
  localStorage.clear();
  document.head.querySelector('meta[name="csrf-token"]')?.remove();
  document.body.innerHTML = "";
});

describe("switching to an AI that may receive less", () => {
  it("tells the user that the earlier messages are not passed on", async () => {
    // Arrange
    await ask("summarize the recording");

    // Act
    choose("out");
    const onChoosing = notes();
    await ask("go on");

    // Assert: with the next question, not on choosing.
    expect([onChoosing, notes()]).toEqual([
      [],
      [
        "Switched the AI model to Outside (may get public files only). It may receive less than the AI before, so the earlier messages are not passed on.",
      ],
    ]);
  });

  it("names the AI and its clearance with every earlier message", async () => {
    // Arrange
    await ask("summarize the recording");
    choose("out");

    // Act
    await ask("go on");

    // Assert: the server decides by these.
    expect(asked[1].history.map((turn) => [turn.destination_id, turn.clearance])).toEqual([
      ["in", "confidential"],
      ["in", "confidential"],
    ]);
  });

  it("says the conversation continues between two with the same clearance", async () => {
    // Arrange
    choose("out");
    await ask("a question");
    choose("out2");

    // Act
    await ask("go on");

    // Assert
    expect(notes()).toEqual([
      "Switched the AI model to Outside 2 (may get public files only) (the conversation continues).",
    ]);
  });
});
