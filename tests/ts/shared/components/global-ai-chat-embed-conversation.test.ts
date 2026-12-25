/**
 * The chat inside the agent panel: one conversation per project, prior turns
 * sent with a new message, the panel told when the user sends, the newest
 * answer shown from its start, and one tap on an action asks about it.
 */

import { describe, expect, it, vi } from "vitest";

import {
  EMBED_SENT_MESSAGE,
  carryConversation,
  collectHistory,
  embedPagePath,
  embedConversationPlace,
  embedConversationTitle,
  notifyParentSent,
  pageConversationId,
  readPageSession,
  scrollToStart,
  writePageSession,
} from "@/components/_global-ai-chat/embed-conversation";
import {
  appendSubSteps,
  appendToolTags,
  markToolStatus,
} from "@/components/_global-ai-chat/tool-tags";
import {
  appendConfirmButton,
  appendOpenLink,
} from "@/components/_global-ai-chat/message-actions";
import { AIPanelChatMode } from "@/components/_global-ai-chat/chat-mode";
import { isSentFromFrame } from "@/components/_site-dock/chat-panel";
import { capabilityPrompt } from "@/components/chat-welcome";
import { collapseBreaks } from "@/components/_global-ai-chat/markdown-render";

function memoryStorage(): Storage {
  const data = new Map<string, string>();
  return {
    get length() {
      return data.size;
    },
    clear: () => data.clear(),
    getItem: (k) => data.get(k) ?? null,
    key: (i) => [...data.keys()][i] ?? null,
    removeItem: (k) => void data.delete(k),
    setItem: (k, v) => void data.set(k, String(v)),
  };
}

describe("agent panel conversation", () => {
  it("knows the page only inside the panel", () => {
    expect([
      embedPagePath("?embed=1&ctx_path=%2Fapps%2Fwriter%2F"),
      embedPagePath("?ctx_path=%2Fapps%2Fwriter%2F"),
      embedPagePath("?embed=1&ctx_path=https%3A%2F%2Fevil"),
    ]).toEqual(["/apps/writer/", null, null]);
  });

  it("goes along to the page of a project that the assistant opens", () => {
    // Arrange: begun on "new project", where no project is selected.
    const storage = memoryStorage();
    writePageSession(storage, "/new/", 7);

    // Act
    carryConversation(storage, "/apps/live-paper/?project=me%2Fmy-first-study", 7);
    carryConversation(storage, "/apps/live-paper/", 7);

    // Assert
    const place = embedConversationPlace(
      "?embed=1&ctx_path=%2Fapps%2Flive-paper%2F&project=me%2Fmy-first-study",
    )!;
    expect([readPageSession(storage, place), readPageSession(storage, "/new/")]).toEqual([
      7, 7,
    ]);
  });

  it("keeps one conversation per page and forgets it on a new one", () => {
    const storage = memoryStorage();
    writePageSession(storage, "/apps/writer/", 42);
    writePageSession(storage, "/u/p/", 7);
    const kept = [
      readPageSession(storage, "/apps/writer/"),
      readPageSession(storage, "/u/p/"),
    ];
    writePageSession(storage, "/apps/writer/", null);
    expect([...kept, readPageSession(storage, "/apps/writer/")]).toEqual([
      42,
      7,
      null,
    ]);
  });

  it("reopens the kept conversation, else the newest named after the page", () => {
    const sessions = [
      { id: 9, title: "Writer" },
      { id: 5, title: "first-study" },
      { id: 3, title: "first-study" },
    ];
    expect([
      pageConversationId(sessions, 3, "first-study"),
      pageConversationId(sessions, 77, "first-study"),
      pageConversationId(sessions, null, "Live Paper"),
      embedConversationTitle("?embed=1&ctx_path=%2Fu%2Fp%2F&ctx_title=first-study+%C2%B7+SciTeX"),
    ]).toEqual([3, 5, null, "first-study"]);
  });

  it("belongs to the project in every app, to the page without one", () => {
    const writer = "?embed=1&ctx_path=%2Fapps%2Fwriter%2F&project=lab%2Fgenes";
    const scholar = "?embed=1&ctx_path=%2Fapps%2Fscholar%2F&project=lab%2Fgenes";
    const none = "?embed=1&ctx_path=%2Fapps%2Fscholar%2F";
    expect([writer, scholar, none, "?project=lab%2Fgenes"].map(embedConversationPlace)).toEqual([
      "@lab/genes",
      "@lab/genes",
      "/apps/scholar/",
      null,
    ]);
  });

  it("is named after the project, so another device finds it", () => {
    const search = "?embed=1&ctx_path=%2Fapps%2Fwriter%2F&ctx_title=Writer&project=lab%2Fgenes";
    expect(embedConversationTitle(search)).toBe("lab/genes");
  });

  it("sends the last turns of the project back, oldest first, across models", () => {
    const box = document.createElement("div");
    const scope = JSON.stringify(["qwen", "demo/seri"]);
    const add = (cls: string, text: string, historyScope = scope) => {
      const el = document.createElement("div");
      el.className = `stx-shell-ai-msg ${cls}`;
      el.textContent = text;
      if (historyScope) el.dataset.historyScope = historyScope;
      box.appendChild(el);
    };
    for (let i = 1; i <= 4; i++) {
      add("user", `q${i}`);
      add("assistant", `a${i}`);
    }
    add("error", "network");
    add("user", "legacy transcript", "");
    add(
      "assistant",
      "different provider",
      JSON.stringify(["other", "demo/seri"]),
    );
    add("user", "different project", JSON.stringify(["qwen", "demo/other"]));
    const turns = collectHistory(box, scope);
    // Another model's answer in the same project stays in the conversation;
    // another project's message, an error and an unscoped line do not.
    expect(turns.map((t) => `${t.role}:${t.text}`)).toEqual([
      "user:q1",
      "assistant:a1",
      "user:q2",
      "assistant:a2",
      "user:q3",
      "assistant:a3",
      "user:q4",
      "assistant:a4",
      "assistant:different provider",
    ]);
  });

  it("sends an answer's own words, not the steps and cards beside them", () => {
    // Arrange
    const box = document.createElement("div");
    const scope = JSON.stringify(["qwen", "demo/seri"]);
    const el = document.createElement("div");
    el.className = "stx-shell-ai-msg assistant";
    el.dataset.historyScope = scope;
    el.textContent = "The article is shorter now.";
    box.appendChild(el);
    appendToolTags(el, ["Edit the article"]);
    markToolStatus(el, "Edit the article", "ok", 4400, undefined, undefined, "v3");
    appendSubSteps(el, "Edit the article", [{ label: "write", status: "ok" }]);
    appendConfirmButton(el, "t", "Publish", "Run it?");
    appendOpenLink(el, "/a/draft.md", "Draft");
    const before = el.innerHTML;
    // Act
    const turns = collectHistory(box, scope);
    // Assert
    expect([turns.map((t) => t.text), el.innerHTML === before]).toEqual([
      ["The article is shorter now."],
      true,
    ]);
  });

  it("keeps the conversation when the AI model changes and says so once", async () => {
    const fetch = vi.fn(async (_url: string, _options: RequestInit) =>
      new Response(JSON.stringify({ error: "Fixture stopped" }), { status: 400 }),
    );
    vi.stubGlobal("fetch", fetch);
    window.history.replaceState(null, "", "?project=demo%2Fseri");
    const messagesEl = document.createElement("div");
    const inputEl = document.createElement("textarea");
    const modelBadge = document.createElement("span");
    modelBadge.dataset.destinationId = "new-destination";
    inputEl.value = "Summarize this synthetic survey";
    const csrf = document.createElement("meta");
    csrf.name = "csrf-token";
    csrf.content = "fixture-only";
    document.head.append(csrf);
    const panel = new AIPanelChatMode();
    try {
      panel.init({
        messagesEl, inputEl, modelBadge, volBars: [],
        sendBtn: null, speakBtn: null, micBtn: null, sttModelSelect: null,
        imagePreviewEl: null, imageFileInput: null, cameraBtn: null, sketchBtn: null,
      }, {}, false);
      panel.loadSessionMessages([{
        id: 1, role: "user", text: "Earlier draft",
        history_scope: JSON.stringify(["old-destination", "demo/seri"]),
        tools_used: [], media: [],
      }], 1);
      await panel.send();

      const [, options] = fetch.mock.calls[0];
      expect(JSON.parse(String(options.body))).toMatchObject({
        prompt: "Summarize this synthetic survey",
        destination_id: "new-destination",
        context: { project_slug: "demo/seri" },
        history: [{ role: "user", text: "Earlier draft" }],
        model_switched: true,
      });
      // A neutral note (not an error): the model changed, the conversation goes on.
      const note = messagesEl.querySelector('[role="status"]');
      expect([note?.textContent, note?.classList.contains("note"), note?.classList.contains("error")])
        .toEqual(["Switched the AI model to new-destination (the conversation continues).", true, false]);
    } finally {
      vi.unstubAllGlobals();
      csrf.remove();
      window.history.replaceState(null, "", "/");
      localStorage.clear();
    }
  });

  it("starts a new conversation when the project changes", async () => {
    const fetch = vi.fn(async (_url: string, _options: RequestInit) =>
      new Response(JSON.stringify({ error: "Fixture stopped" }), { status: 400 }),
    );
    vi.stubGlobal("fetch", fetch);
    window.history.replaceState(null, "", "?project=demo%2Fother");
    const messagesEl = document.createElement("div");
    const inputEl = document.createElement("textarea");
    const modelBadge = document.createElement("span");
    modelBadge.dataset.destinationId = "same-destination";
    inputEl.value = "A question about the other project";
    const csrf = document.createElement("meta");
    csrf.name = "csrf-token";
    csrf.content = "fixture-only";
    document.head.append(csrf);
    const panel = new AIPanelChatMode();
    try {
      panel.init({
        messagesEl, inputEl, modelBadge, volBars: [],
        sendBtn: null, speakBtn: null, micBtn: null, sttModelSelect: null,
        imagePreviewEl: null, imageFileInput: null, cameraBtn: null, sketchBtn: null,
      }, {}, false);
      panel.loadSessionMessages([{
        id: 1, role: "user", text: "About the first project",
        history_scope: JSON.stringify(["same-destination", "demo/seri"]),
        tools_used: [], media: [],
      }], 1);
      await panel.send();

      const body = JSON.parse(String(fetch.mock.calls[0][1].body));
      const note = messagesEl.querySelector('[role="status"]');
      expect([body.history, body.model_switched, note?.textContent]).toEqual([
        [],
        undefined,
        "The project changed, so a new conversation starts here.",
      ]);
    } finally {
      vi.unstubAllGlobals();
      csrf.remove();
      window.history.replaceState(null, "", "/");
      localStorage.clear();
    }
  });

  it("tells the parent page only from inside the panel", () => {
    const calls: unknown[][] = [];
    const inPanel = {
      parent: { postMessage: (...args: unknown[]) => calls.push(args) },
      location: {
        search: "?embed=1&ctx_path=%2Fu%2Fp%2F",
        origin: "https://scitex.ai",
      },
    } as unknown as Window;
    const topLevel = { location: { search: "" } } as unknown as Window;
    (topLevel as unknown as { parent: Window }).parent = topLevel;
    const sent = [notifyParentSent(inPanel), notifyParentSent(topLevel)];
    expect([sent, calls]).toEqual([
      [true, false],
      [[{ type: EMBED_SENT_MESSAGE }, "https://scitex.ai"]],
    ]);
  });

  it("grows the sheet only for its own frame's notice", () => {
    const frame = {} as Window;
    const ok = { origin: "https://scitex.ai", source: frame, data: { type: EMBED_SENT_MESSAGE } };
    const verdicts = [
      ok,
      { ...ok, origin: "https://evil.example" },
      { ...ok, source: {} as Window },
      { ...ok, data: { type: "other" } },
    ].map((e) =>
      isSentFromFrame(e as unknown as MessageEvent, frame, "https://scitex.ai"),
    );
    expect(verdicts).toEqual([true, false, false, false]);
  });

  it("scrolls the start of the newest answer to the top", () => {
    const box = document.createElement("div");
    const answer = document.createElement("div");
    box.scrollTop = 0;
    box.getBoundingClientRect = () => ({ top: 100 }) as DOMRect;
    answer.getBoundingClientRect = () => ({ top: 700 }) as DOMRect;
    expect(scrollToStart(box, answer)).toBe(592);
  });
});

describe("What can I do here?", () => {
  it("one tap asks the item's question; elsewhere asks nothing", () => {
    const list = document.createElement("div");
    list.innerHTML =
      '<button data-capability-prompt="How do I create a project?">' +
      "<span>Create a project</span></button><p>text</p>";
    const title = list.querySelector("span");
    const other = list.querySelector("p");
    expect([capabilityPrompt(title), capabilityPrompt(other)]).toEqual([
      "How do I create a project?",
      null,
    ]);
  });
});

describe("answer line breaks", () => {
  it("keeps every single break and collapses only runs", () => {
    expect(collapseBreaks("a<br>b<br>c<br><br>\n<br/>d")).toBe(
      "a<br>b<br>c<br>d",
    );
  });
});
