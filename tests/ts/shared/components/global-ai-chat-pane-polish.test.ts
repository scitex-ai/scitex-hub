/**
 * The assistant pane, compact and keyboard-friendly (operator feedback
 * 2026-12-17): a copy icon in each answer's corner (also on right-click), no
 * avatar or copy rows, Alt+A to reach the message box, Ctrl/Cmd+U to attach
 * a file, a header that names the project rather than the open page, and a
 * collapse button that says where the panel goes.
 */

import {
  clearAttachments,
  composeMessage,
  pendingAttachments,
} from "@/components/_global-ai-chat/attachments";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { appendCopyButton } from "@/components/_global-ai-chat/message-actions";
import { bindAnswerContextMenu } from "@/components/_global-ai-chat/message-context-menu";
import {
  attachFiles,
  focusComposer,
  initComposerKeys,
  visibleComposer,
} from "@/components/_global-ai-chat/composer-keys";
import { initKeyboardShortcuts } from "@/components/keyboard-shortcuts";
import { isFocusChord } from "@/components/_site-dock/agent-panel-keys";
import { projectLabel } from "@/components/_site-dock/agent-panel-state";
import { initChatPanel } from "@/components/_site-dock/chat-panel";

const ROOT = resolve(__dirname, "../../../..");

function css(relpath: string): string {
  return readFileSync(resolve(ROOT, relpath), "utf-8").replace(/\/\*[\s\S]*?\*\//g, "");
}

function rule(source: string, selector: string): string {
  const at = source.indexOf(`${selector} {`);
  if (at < 0) throw new Error(`missing CSS rule for ${selector}`);
  return source.slice(at, source.indexOf("}", at));
}

function stubClipboard() {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", {
    value: { writeText },
    configurable: true,
  });
  return writeText;
}

function answer(text: string): { messages: HTMLElement; msg: HTMLElement } {
  document.body.innerHTML = `
    <span hidden data-ai-copy-words data-copy="コピー" data-copied="コピーしました"></span>
    <div id="stx-shell-ai-messages"></div>`;
  const messages = document.getElementById("stx-shell-ai-messages")!;
  const msg = document.createElement("div");
  msg.className = "stx-shell-ai-msg assistant";
  msg.innerHTML = `<p>${text}</p>`;
  messages.appendChild(msg);
  appendCopyButton(msg, text);
  return { messages, msg };
}

afterEach(() => {
  window.getSelection()?.removeAllRanges();
  document.body.innerHTML = "";
});

describe("copy an answer", () => {
  it("copies the answer from the icon in its corner", async () => {
    // Arrange
    const writeText = stubClipboard();
    const { msg } = answer("回答の本文");
    const icon = msg.querySelector<HTMLButtonElement>(".stx-shell-ai-msg-copy")!;

    // Act
    icon.click();
    await Promise.resolve();

    // Assert: the icon is the answer's first child (positioned in its corner).
    expect([writeText.mock.calls, msg.firstElementChild === icon]).toEqual([
      [["回答の本文"]],
      true,
    ]);
  });

  it("copies the answer from the right-click menu", async () => {
    // Arrange
    const writeText = stubClipboard();
    const { messages, msg } = answer("右クリックで");
    bindAnswerContextMenu(messages);
    const event = new MouseEvent("contextmenu", { bubbles: true, cancelable: true });

    // Act
    msg.querySelector("p")!.dispatchEvent(event);
    const item = document.querySelector<HTMLButtonElement>(".stx-app-context-menu__item");
    item?.click();
    await Promise.resolve();

    // Assert
    expect([event.defaultPrevented, item?.textContent, writeText.mock.calls]).toEqual([
      true,
      "コピー",
      [["右クリックで"]],
    ]);
  });

  it("leaves the browser's menu alone while text is selected", () => {
    // Arrange
    const { messages, msg } = answer("選択中");
    bindAnswerContextMenu(messages);
    const range = document.createRange();
    range.selectNodeContents(msg.querySelector("p")!);
    window.getSelection()!.addRange(range);
    const event = new MouseEvent("contextmenu", { bubbles: true, cancelable: true });

    // Act
    msg.querySelector("p")!.dispatchEvent(event);

    // Assert
    expect([event.defaultPrevented, document.querySelector(".stx-app-context-menu")]).toEqual([
      false,
      null,
    ]);
  });
});

describe("answers take no extra rows", () => {
  it("draws no avatar row and keeps the copy icon out of the text flow", () => {
    // Arrange
    const pane = css("static/workspace_app/css/workspace-chat-pane.css");
    const shared = css("static/shared/css/components/assistant-status.css");

    // Act
    const avatar = rule(pane, "#pane-chat .stx-shell-ai-msg.assistant::after");
    const copy = rule(shared, ".stx-shell-ai-msg-copy");

    // Assert
    expect([
      /content:/.test(avatar),
      /display:\s*none/.test(avatar),
      /position:\s*absolute/.test(copy),
      /margin-top/.test(copy),
    ]).toEqual([false, true, true, false]);
  });

  it("starts the message box at four lines and lets it grow", () => {
    // Arrange
    const pane = css("static/workspace_app/css/workspace-chat-pane.css");

    // Act
    const input = rule(pane, "#pane-chat .stx-shell-ai-input");

    // Assert
    expect(input).toMatch(/min-height:\s*6em/);
  });
});

describe("keyboard: Alt+A and Ctrl/Cmd+U", () => {
  beforeAll(() => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
    initKeyboardShortcuts();
    initComposerKeys();
  });

  beforeEach(() => {
    document.body.innerHTML = `
      <div class="ws-chat-pane" id="ws-chat-pane">
        <textarea id="chat-welcome-input"></textarea>
      </div>
      <textarea id="stx-shell-ai-input"></textarea>`;
  });

  it("treats Option+A on a Mac (key 'å') as Alt+A", () => {
    const mac = { key: "å", code: "KeyA", altKey: true, ctrlKey: false, metaKey: false, shiftKey: false };
    const typing = { ...mac, key: "a", altKey: false };
    expect([isFocusChord(mac), isFocusChord(typing)]).toEqual([true, false]);
  });

  it("focuses the box the user sees: the welcome box, then the conversation's", () => {
    // Act
    const first = focusComposer();
    document.getElementById("ws-chat-pane")!.classList.add("has-messages");
    const later = focusComposer();

    // Assert
    expect([first?.id, later?.id, document.activeElement?.id]).toEqual([
      "chat-welcome-input",
      "stx-shell-ai-input",
      "stx-shell-ai-input",
    ]);
  });

  it.each([
    ["Ctrl+U", { ctrlKey: true }],
    ["Cmd+U", { metaKey: true }],
  ])("%s opens the file picker", (_name, mods) => {
    // Arrange
    const click = vi.spyOn(HTMLInputElement.prototype, "click").mockImplementation(() => undefined);
    const event = new KeyboardEvent("keydown", { key: "u", bubbles: true, cancelable: true, ...mods });

    // Act
    document.getElementById("stx-shell-ai-input")!.dispatchEvent(event);

    // Assert
    const picker = click.mock.contexts[0] as HTMLInputElement | undefined;
    click.mockRestore();
    expect([picker?.id, picker?.type, picker?.multiple, event.defaultPrevented]).toEqual([
      "stx-shell-ai-attach-file",
      "file",
      true,
      true,
    ]);
  });

  it("the attach button opens the same picker", () => {
    // Arrange
    document.body.insertAdjacentHTML("beforeend", '<button data-ai-attach><i class="fas fa-paperclip"></i></button>');
    const click = vi.spyOn(HTMLInputElement.prototype, "click").mockImplementation(() => undefined);

    // Act
    document.querySelector<HTMLElement>("[data-ai-attach] i")!.click();

    // Assert
    const picker = click.mock.contexts[0] as HTMLInputElement | undefined;
    click.mockRestore();
    expect(picker?.id).toBe("stx-shell-ai-attach-file");
  });

  it("keeps typing in search when an attachment finishes uploading", async () => {
    clearAttachments();
    const search = document.createElement("input");
    document.body.append(search);
    const chat = visibleComposer()!;
    chat.value = "下書き";
    let finish!: (paths: string[]) => void;
    const upload = new Promise<string[]>((resolve) => { finish = resolve; });

    const pending = attachFiles([new File([], "sample.csv")] as unknown as FileList, () => upload);
    expect(document.activeElement).toBe(chat);
    search.focus();
    finish(["/mock/sample.csv"]);
    await pending;

    expect(document.activeElement).toBe(search);
    expect(chat.value).toBe("下書き");
    expect(pendingAttachments()).toEqual(["/mock/sample.csv"]);
    clearAttachments();
  });

  it("shows the uploaded file as a name chip; only the model gets the path", async () => {
    // Arrange
    clearAttachments();
    document.body.insertAdjacentHTML("beforeend", "<span hidden data-ai-attached-label>添付</span>");
    const upload = vi.fn().mockResolvedValue(["/home/u/downloads/data.csv"]);
    const files = [new File([], "data.csv")] as unknown as FileList;

    // Act
    await attachFiles(files, upload);
    const message = composeMessage("集計して");

    // Assert
    const chip = document.querySelector(".stx-shell-ai-attach-chip");
    expect([
      upload.mock.calls.length,
      visibleComposer()?.value,
      chip?.firstChild?.textContent,
      document.body.textContent?.includes("/home/u/downloads"),
      message.prompt,
      message.modelPrompt.includes("- /home/u/downloads/data.csv"),
    ]).toEqual([1, "", "添付: data.csv", false, "集計して\n添付: data.csv", true]);
    clearAttachments();
  });

  it("removes a chip with its button and sends nothing for it", async () => {
    // Arrange
    clearAttachments();
    await attachFiles([new File([], "a.txt"), new File([], "b.txt")] as unknown as FileList, vi.fn().mockResolvedValue(["/x/a.txt", "/x/b.txt"]));

    // Act
    document.querySelector<HTMLButtonElement>(".stx-shell-ai-attach-remove")!.click();

    // Assert
    expect([pendingAttachments(), document.querySelectorAll(".stx-shell-ai-attach-chip").length]).toEqual([
      ["/x/b.txt"],
      1,
    ]);
    clearAttachments();
  });
});

describe("agent panel header", () => {
  function mountPanel() {
    document.body.innerHTML = `
      <nav data-site-dock><a href="/chat/" data-dock-chat-toggle>Chat</a></nav>
      <button data-dock-chat-launcher hidden>Ask</button>
      <section data-dock-chat-panel hidden>
        <header data-dock-chat-head>
          <span data-dock-chat-title></span>
          <button data-dock-chat-minimize data-label-side-left="Collapse to the left (Alt+A)" data-label-side-right="Collapse to the right (Alt+A)"
                  data-label-sheet="Minimize (Alt+A)"></button>
          <button data-dock-chat-close></button>
        </header>
        <p data-dock-chat-loading hidden></p>
        <iframe data-dock-chat-frame></iframe>
      </section>`;
    initChatPanel(document.querySelector<HTMLElement>("[data-site-dock]")!, {
      navigate: vi.fn(),
    });
    return document.querySelector<HTMLElement>("[data-dock-chat-panel]")!;
  }

  beforeEach(() => {
    localStorage.clear();
    Object.defineProperty(window, "innerWidth", { value: 1280, configurable: true });
    Object.defineProperty(window, "innerHeight", { value: 780, configurable: true });
    vi.stubGlobal("matchMedia", vi.fn(() => ({ matches: false, addEventListener: vi.fn() })));
  });

  it("names the project, never the open page", () => {
    // Arrange
    document.title = "SERI Demo App · SciTeX";
    window.history.replaceState(null, "", "/apps/seri/?project=owner/demo-study");
    const panel = mountPanel();

    // Act
    document.querySelector<HTMLElement>("[data-dock-chat-launcher]")!.click();

    // Assert
    const title = panel.querySelector<HTMLElement>("[data-dock-chat-title]")!;
    expect([title.textContent, title.title, projectLabel(null)]).toEqual([
      "demo-study",
      "owner/demo-study",
      "",
    ]);
  });

  it("Alt+A opens the panel and its collapse button says it folds to the left", () => {
    // Arrange
    window.history.replaceState(null, "", "/apps/seri/");
    const panel = mountPanel();

    // Act
    document.dispatchEvent(
      new KeyboardEvent("keydown", { key: "a", code: "KeyA", altKey: true, bubbles: true, cancelable: true }),
    );

    // Assert
    const collapse = panel.querySelector<HTMLElement>("[data-dock-chat-minimize]")!;
    expect([panel.hidden, panel.dataset.mode, collapse.title]).toEqual([
      false,
      "side",
      "Collapse to the left (Alt+A)",
    ]);
  });
});
