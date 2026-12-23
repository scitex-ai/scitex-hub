/** A half-written message survives a reload of the page in the same tab. */

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { keepMessageDraft } from "@/components/_global-ai-chat/message-draft";

function openPage(classes = ""): void {
  document.body.innerHTML = `
    <div class="ws-chat-pane ${classes}"><textarea id="chat-welcome-input"></textarea></div>
    <textarea id="stx-shell-ai-input"></textarea>`;
}

const box = (id: string) => document.getElementById(id) as HTMLTextAreaElement;

/** Type into a box of one page, leave it, and open the next page. */
function reloadWith(id: string, text: string, classes = ""): void {
  openPage(classes);
  keepMessageDraft();
  box(id).value = text;
  box(id).focus();
  window.dispatchEvent(new Event("pagehide"));
  openPage(classes);
}

describe("a half-written message", () => {
  beforeEach(() => {
    sessionStorage.clear();
    document.body.dataset.accountId = "7";
  });
  afterEach(() => sessionStorage.clear());

  it("is back in the box of an empty conversation", () => {
    reloadWith("chat-welcome-input", "half a question");
    keepMessageDraft();
    expect(box("chat-welcome-input").value).toBe("half a question");
  });

  it("is back in the box under the messages", () => {
    reloadWith("stx-shell-ai-input", "and then", "has-messages");
    keepMessageDraft();
    expect(box("stx-shell-ai-input").value).toBe("and then");
  });

  it("has the cursor again", () => {
    reloadWith("chat-welcome-input", "half a question");
    keepMessageDraft();
    expect(document.activeElement).toBe(box("chat-welcome-input"));
  });

  it("does not replace what was typed on the new page", () => {
    reloadWith("chat-welcome-input", "old");
    box("chat-welcome-input").value = "new";
    keepMessageDraft();
    expect(box("chat-welcome-input").value).toBe("new");
  });

  it("is not a message sent from the box that is now hidden", () => {
    reloadWith("chat-welcome-input", "sent already", "has-messages");
    keepMessageDraft();
    expect(box("chat-welcome-input").value).toBe("");
  });

  it("is not shown to another account", () => {
    reloadWith("chat-welcome-input", "private");
    document.body.dataset.accountId = "8";
    keepMessageDraft();
    expect(box("chat-welcome-input").value).toBe("");
  });
});
