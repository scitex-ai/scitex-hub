/**
 * The pane's context meter: how much context the AI used, and what used it.
 *
 * Operator, 2026-12-22 (uid 3546). The server measures the turn (``context_usage``
 * stream event); the pane shows it, keeps it across a reload, and never
 * invents a limit for a model whose window is unknown. The markup is the real
 * template's (its ``trans`` tags give their English text).
 */

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  type ContextUsage,
  initContextMeter,
  restoreContextUsage,
  showContextText,
  showContextUsage,
} from "@/components/_global-ai-chat/context-usage";
import { AIPanelChatMode } from "@/components/_global-ai-chat/chat-mode";
import { refreshChatDestination } from "@/components/_global-ai-chat/model-badge";
import { SessionsPanel } from "@/components/_global-ai-chat/sessions-panel";
import { loadMessages } from "@/components/_global-ai-chat/storage";
import { processStream } from "@/components/_global-ai-chat/stream-handler";

const TEMPLATE = readFileSync(
  resolve(__dirname, "../../../../templates/chat/partials/context_usage.html"),
  "utf-8",
)
  .replace(/{% comment %}[\s\S]*?{% endcomment %}/g, "")
  .replace(/{% trans (["'])(.*?)\1 %}/g, "$2")
  .replace(/{%.*?%}|{#.*?#}/g, "");

const USAGE: ContextUsage = {
  used: 6100,
  source: "provider",
  window: 131072,
  destination: "a",
  label: "Groq",
  images: 0,
  parts: {
    instructions: 900,
    skill: 1200,
    tools: 2300,
    history: 1000,
    message: 200,
    tool_results: 500,
  },
  tools: {
    offered: 9,
    available: 474,
    groups: [
      { name: "figrecipe", tools: 6, tokens: 1500 },
      { name: "", tools: 3, tokens: 800 },
    ],
  },
};
const ROWS = [
  { id: "a", provider: "Groq", model: "m1", api_base: "https://g/v1", label: "Groq", context_tokens: 131072 },
  { id: "b", provider: "T", model: "m2", api_base: "https://t/v1", label: "Qwen", context_tokens: 262144 },
  { id: "c", provider: "U", model: "m3", api_base: "https://u/v1", label: "Other" },
];

const q = <T extends HTMLElement = HTMLElement>(selector: string): T =>
  document.querySelector<T>(selector)!;
const meter = (): HTMLElement => q("[data-ai-context]");
const toggle = (): HTMLButtonElement => q<HTMLButtonElement>("[data-context-toggle]");
const panel = (): HTMLElement => q("[data-context-panel]");
const amount = (): string => q("[data-context-amount]").textContent ?? "";
const part = (name: string): string =>
  q(`[data-context-part="${name}"] [data-context-tokens]`).textContent ?? "";

function without(...keys: (keyof ContextUsage)[]): ContextUsage {
  const usage = { ...USAGE };
  for (const key of keys) delete usage[key];
  return usage;
}

function sse(...events: unknown[]): Response {
  const lines = events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("");
  return new Response(`${lines}data: [DONE]\n\n`);
}

async function streamed(...events: unknown[]) {
  const messagesEl = document.createElement("div");
  const msgEl = document.createElement("div");
  messagesEl.appendChild(msgEl);
  return processStream(sse(...events), msgEl, {
    messagesEl,
    modelBadge: null,
    historyScope: "",
    speak: () => undefined,
    autoSpeak: false,
  });
}

/** The real switcher, on destination "a"; returns its select. */
async function switcher(): Promise<HTMLSelectElement> {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      new Response(JSON.stringify({ success: true, destination: ROWS[0], destinations: ROWS })),
    ),
  );
  await refreshChatDestination(q("#stx-shell-ai-model-badge"));
  return q<HTMLSelectElement>("[data-ai-destination-select]");
}

function choose(select: HTMLSelectElement, id: string): void {
  select.value = id;
  select.dispatchEvent(new Event("change"));
}

function pane(): AIPanelChatMode {
  const chat = new AIPanelChatMode();
  chat.init({ messagesEl: document.createElement("div"), volBars: [] } as never, {}, false);
  return chat;
}

beforeEach(() => {
  document.documentElement.lang = "en";
  document.body.innerHTML = `
    <div data-ai-status><select data-ai-destination-select></select>
      <span id="stx-shell-ai-model-badge"></span></div>
    ${TEMPLATE}<button id="outside"></button>`;
  initContextMeter();
});

afterEach(() => {
  showContextUsage(null);
  vi.unstubAllGlobals();
  window.localStorage.clear();
  document.body.innerHTML = "";
});

describe("the context meter", () => {
  it("is hidden until a turn has run", () => {
    // Arrange
    const el = meter();
    // Act
    const hidden = el.hidden;
    // Assert
    expect(hidden).toBe(true);
  });

  it("shows the amount used of the model's window", () => {
    // Arrange
    const usage = USAGE;
    // Act
    showContextUsage(usage);
    // Assert
    expect([meter().hidden, amount()]).toEqual([false, "6.1K / 131K"]);
  });

  it("fills its bar by the share of the window used", () => {
    // Arrange
    const usage = { ...USAGE, window: 12200 };
    // Act
    showContextUsage(usage);
    // Assert
    expect(q("[data-context-bar] > span").style.width).toBe("50%");
  });

  it("shows only the amount used when the window is unknown", () => {
    // Arrange
    const usage = without("window");
    // Act
    showContextUsage(usage);
    // Assert
    expect([amount(), q("[data-context-bar]").hidden]).toEqual(["6.1K tokens", true]);
  });

  it("marks an estimated amount as one", () => {
    // Arrange
    const usage: ContextUsage = { ...USAGE, source: "estimate" };
    // Act
    showContextUsage(usage);
    // Assert
    expect(amount()).toBe("≈6.1K / 131K");
  });

  it("warns when the window is nearly full", () => {
    // Arrange
    const usage = { ...USAGE, window: 6500 };
    // Act
    showContextUsage(usage);
    // Assert
    expect(meter().dataset.level).toBe("high");
  });

  it("names the exact amount for a screen reader", () => {
    // Arrange
    const usage = USAGE;
    // Act
    showContextUsage(usage);
    // Assert
    expect(toggle().getAttribute("aria-label")).toBe(
      "Context used: 6,100 of 131,072 tokens (5%). Show what uses it.",
    );
  });
});

describe("the breakdown", () => {
  it("opens from the meter", () => {
    // Arrange
    showContextUsage(USAGE);
    // Act
    toggle().click();
    // Assert
    expect([panel().hidden, toggle().getAttribute("aria-expanded")]).toEqual([false, "true"]);
  });

  it("closes on Escape and gives the focus back to the meter", () => {
    // Arrange
    showContextUsage(USAGE);
    toggle().click();
    // Act
    panel().dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    // Assert
    expect([panel().hidden, document.activeElement]).toEqual([true, toggle()]);
  });

  it("closes on a click elsewhere", () => {
    // Arrange
    showContextUsage(USAGE);
    toggle().click();
    // Act
    q("#outside").click();
    // Assert
    expect(panel().hidden).toBe(true);
  });

  it("lists what uses the context", () => {
    // Arrange
    const names = Object.keys(USAGE.parts);
    // Act
    showContextUsage(USAGE);
    // Assert
    expect(names.map(part)).toEqual(["900", "1,200", "2,300", "1,000", "200", "500"]);
  });

  it("says how many tools were sent of how many", () => {
    // Arrange
    const usage = USAGE;
    // Act
    showContextUsage(usage);
    // Assert
    expect(q("[data-context-tool-count]").textContent).toBe("9 of 474 tools sent");
  });

  it("counts no tools for a model that is offered none", () => {
    // Arrange
    const tools = { offered: 0, available: 0, groups: [] };
    // Act
    showContextUsage({ ...USAGE, tools });
    // Assert
    expect(q("[data-context-tool-count]").textContent).toBe("");
  });

  it("lists the costliest tool packages, the rest as one row", () => {
    // Arrange
    const usage = USAGE;
    // Act
    showContextUsage(usage);
    // Assert
    const rows = [...q("[data-context-groups]").querySelectorAll("tr")];
    expect(rows.map((r) => [...r.children].map((c) => c.textContent))).toEqual([
      ["figrecipe ×6", "1,500"],
      ["Other packages ×3", "800"],
    ]);
  });

  it("says the split is an estimate even when the total was counted", () => {
    // Arrange
    const usage = USAGE;
    // Act
    showContextUsage(usage);
    // Assert
    expect(q("[data-context-note]").textContent).toContain("The split is an estimate.");
  });

  it("says when the model's limit is not known", () => {
    // Arrange
    const usage = without("window");
    // Act
    showContextUsage(usage);
    // Assert
    expect(q("[data-context-note]").textContent).toContain("limit is not known");
  });

  it("shows a hostile package name as text", () => {
    // Arrange
    const groups = [{ name: "<img src=x>", tools: 1, tokens: 1 }];
    // Act
    showContextUsage({ ...USAGE, tools: { ...USAGE.tools, groups } });
    // Assert
    expect(panel().querySelector("img")).toBeNull();
  });
});

describe("switching the model", () => {
  it("measures the amount against the new model's window", async () => {
    // Arrange
    const select = await switcher();
    showContextUsage(USAGE);
    // Act
    choose(select, "b");
    // Assert
    expect(amount()).toBe("6.1K / 262K");
  });

  it("drops the limit when the new model's window is unknown", async () => {
    // Arrange
    const select = await switcher();
    showContextUsage(USAGE);
    // Act
    choose(select, "c");
    // Assert
    expect(amount()).toBe("6.1K tokens");
  });

  it("says which model the amount was measured with", async () => {
    // Arrange
    const select = await switcher();
    showContextUsage(USAGE);
    // Act
    choose(select, "b");
    // Assert
    expect(q("[data-context-note]").textContent).toContain("Measured with Groq.");
  });
});

describe("a turn's stream", () => {
  it("updates the meter with the newest count", async () => {
    // Arrange
    const events = [
      { type: "context_usage", ...USAGE, used: 9000, source: "estimate" },
      { type: "chunk", text: "Hi" },
      { type: "context_usage", ...USAGE },
    ];
    // Act
    await streamed(...events);
    // Assert
    expect(amount()).toBe("6.1K / 131K");
  });

  it("keeps the count when the turn fails", async () => {
    // Arrange
    const events = [
      { type: "context_usage", ...USAGE },
      { type: "error", message: "Too large" },
    ];
    // Act
    await streamed(...events);
    // Assert
    expect(meter().hidden).toBe(false);
  });

  it("saves the count with the answer in the browser", async () => {
    // Arrange
    const events = [
      { type: "context_usage", ...USAGE },
      { type: "chunk", text: "Hi" },
    ];
    // Act
    await streamed(...events);
    // Assert
    expect(loadMessages()[0].contextUsage).toEqual(USAGE);
  });
});

describe("a reload", () => {
  it("shows the newest saved count of the conversation", () => {
    // Arrange
    const messages = [
      { context_usage: { ...USAGE, used: 100 } },
      { context_usage: USAGE },
      { context_usage: {} },
    ];
    // Act
    restoreContextUsage(messages);
    // Assert
    expect(amount()).toBe("6.1K / 131K");
  });

  it("hides the meter for a conversation with no count", () => {
    // Arrange
    showContextUsage(USAGE);
    // Act
    restoreContextUsage([{ context_usage: {} }]);
    // Assert
    expect(meter().hidden).toBe(true);
  });

  it("shows a reopened session's count in the pane", () => {
    // Arrange
    const saved = { id: 1, role: "assistant", text: "Hi", tools_used: [], media: [], context_usage: USAGE };
    // Act
    pane().loadSessionMessages([saved as never], 1);
    // Assert
    expect(amount()).toBe("6.1K / 131K");
  });

  it("hides the meter when a new conversation starts", () => {
    // Arrange
    const chat = pane();
    showContextUsage(USAGE);
    // Act
    chat.clearChat();
    // Assert
    expect(meter().hidden).toBe(true);
  });

  it("sends the count to the server with the saved answer", async () => {
    // Arrange
    const bodies: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init?: RequestInit) => {
        if (init?.body) bodies.push(String(init.body));
        return new Response(JSON.stringify({ sessions: [] }));
      }),
    );
    const sessions = new SessionsPanel();
    sessions.currentSessionId = 5;
    // Act
    await sessions.saveMessage("assistant", "Hi", [], undefined, "", USAGE);
    // Assert
    expect(JSON.parse(bodies[0]).context_usage).toEqual(USAGE);
  });
});

describe("older messages that no longer fit", () => {
  const line = (): HTMLElement => q("[data-context-left-out]");

  beforeEach(() => {
    document.body.innerHTML = TEMPLATE;
  });

  it("are said without opening the breakdown", () => {
    showContextUsage({ ...USAGE, history_left_out: 14 });
    expect([line().hidden, panel().hidden, /14 oldest messages/.test(line().textContent!)]).toEqual([
      false,
      true,
      true,
    ]);
  });

  it("are not mentioned when everything fits", () => {
    showContextUsage({ ...USAGE, history_left_out: 14 });
    showContextUsage(USAGE);
    expect([line().hidden, line().textContent]).toEqual([true, ""]);
  });
});

describe("the text the AI was given", () => {
  const SECTIONS = [
    { part: "instructions", text: "Fixed <b>instructions</b>." },
    { part: "tools", text: "plot: draws", count: 1 },
    { part: "history", role: "assistant", text: "first answer", cut: 1200 },
    { part: "message", role: "user", text: "now" },
  ];
  const summaries = (): string[] =>
    [...document.querySelectorAll("[data-context-sections] summary")].map(
      (el) => el.textContent ?? "",
    );

  beforeEach(() => {
    document.body.innerHTML = TEMPLATE;
  });

  it("is listed in the order it was sent", async () => {
    await streamed({ type: "context_text", sections: SECTIONS }, { type: "chunk", text: "ok" });
    expect(summaries()).toEqual([
      "Instructions (system prompt)",
      "Tool definitions (1)",
      "Earlier answer",
      "Your message",
    ]);
  });

  it("is shown as text, never as markup", () => {
    showContextText(SECTIONS);
    const first = q("[data-context-sections] pre");
    expect([first.textContent, first.children.length]).toEqual(["Fixed <b>instructions</b>.", 0]);
  });

  it("says how much is not listed", () => {
    showContextText(SECTIONS);
    expect(q("[data-context-sections] p").textContent).toContain("1,200 more characters");
  });

  it("goes when another conversation opens", () => {
    showContextText(SECTIONS);
    restoreContextUsage([{ context_usage: USAGE }]);
    expect([q("[data-context-text]").hidden, summaries()]).toEqual([true, []]);
  });
});
