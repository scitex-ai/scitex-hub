/**
 * Deleting a conversation asks first, and while an answer is running a new
 * chat, a delete and a change of conversation do nothing: beside an app and
 * in the full chat alike.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SessionsPanel } from "@/components/_global-ai-chat/sessions-panel";

const EMBED = "/chat/?embed=1&ctx_path=%2Fapps%2Fwriter%2F";
const FULL = "/chat/";
const ASK = "この会話を削除しますか？";

/** The user's two conversations on the server. */
function serve(deleteStatus = 200): string[] {
  let sessions = [5, 6].map((id) => ({
    id,
    title: `Talk ${id}`,
    share_token: `t${id}`,
    is_shared: false,
  }));
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const id = Number(url.match(/sessions\/(\d+)/)?.[1]);
      if (init?.method === "DELETE") {
        calls.push(`DELETE ${id}`);
        if (deleteStatus === 200) sessions = sessions.filter((s) => s.id !== id);
        return new Response("{}", { status: deleteStatus });
      }
      if (id) return new Response(JSON.stringify({ session_id: id, title: "", messages: [] }));
      return new Response(JSON.stringify({ sessions }));
    }),
  );
  return calls;
}

const settle = async () => {
  for (let i = 0; i < 5; i++) await new Promise((resolve) => setTimeout(resolve, 0));
};

/** The pane with conversation 5 open. */
async function openPane(address: string): Promise<{ panel: SessionsPanel; cleared: () => number }> {
  window.history.replaceState({}, "", address);
  document.body.innerHTML = `
    <span data-ai-delete-words data-label="削除" data-one="${ASK}"
      data-many="選んだ会話を削除しますか？" data-failed="削除できませんでした"></span>
    <div class="stx-shell-ai-sessions-bar">
      <button class="stx-shell-ai-new-chat"></button>
      <div id="stx-shell-ai-sessions-list"></div>
    </div>`;
  let cleared = 0;
  const panel = new SessionsPanel();
  panel.init(
    document.getElementById("stx-shell-ai-sessions-list")!,
    () => undefined,
    () => (cleared += 1),
  );
  await settle();
  await panel.switchSession(5);
  return { panel, cleared: () => cleared };
}

const press = (selector: string) =>
  document.querySelector<HTMLElement>(selector)!.click();
const DELETE_OPEN = ".active .stx-shell-ai-session-del";

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  vi.stubGlobal("confirm", vi.fn(() => true));
  vi.stubGlobal("alert", vi.fn());
});

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe.each([
  ["beside an app", EMBED],
  ["in the full chat", FULL],
])("deleting a conversation %s", (_where, address) => {
  it("asks first, and deletes nothing when the user says no", async () => {
    // Arrange
    const calls = serve();
    await openPane(address);
    vi.stubGlobal("confirm", vi.fn(() => false));
    // Act
    press(DELETE_OPEN);
    await settle();
    // Assert
    expect([vi.mocked(window.confirm).mock.calls, calls]).toEqual([[[ASK]], []]);
  });

  it("deletes the open conversation and starts a new one after a yes", async () => {
    // Arrange
    const calls = serve();
    const { panel } = await openPane(address);
    // Act
    press(DELETE_OPEN);
    await settle();
    // Assert
    expect([calls, panel.currentSessionId]).toEqual([["DELETE 5"], null]);
  });

  it("keeps the conversation open and says so when it was not deleted", async () => {
    // Arrange
    serve(500);
    const { panel } = await openPane(address);
    // Act
    press(DELETE_OPEN);
    await settle();
    // Assert
    expect([panel.currentSessionId, vi.mocked(window.alert).mock.calls]).toEqual([
      5,
      [["削除できませんでした"]],
    ]);
  });

  it("does nothing while an answer is running, nor does a new chat", async () => {
    // Arrange
    const calls = serve();
    const { panel, cleared } = await openPane(address);
    panel.setBusy(true);
    // Act
    press(DELETE_OPEN);
    press(".stx-shell-ai-new-chat");
    await panel.switchSession(6);
    await settle();
    // Assert
    expect([
      calls,
      vi.mocked(window.confirm).mock.calls,
      cleared(),
      panel.currentSessionId,
      document.querySelector(DELETE_OPEN)?.getAttribute("aria-disabled"),
    ]).toEqual([[], [], 0, 5, "true"]);
  });

  it("starts a new chat again once the answer is complete", async () => {
    // Arrange
    serve();
    const { panel } = await openPane(address);
    panel.setBusy(true);
    panel.setBusy(false);
    // Act
    press(".stx-shell-ai-new-chat");
    // Assert
    expect(panel.currentSessionId).toBeNull();
  });
});
