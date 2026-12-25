/**
 * 「新しい会話」 in the agent panel survives a reload (dev 2026-12-22): after
 * the user starts a new conversation and reloads, the panel shows the new,
 * empty one, not the page's previous conversation. Otherwise the page keeps
 * its one conversation across a reload.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SessionsPanel } from "@/components/_global-ai-chat/sessions-panel";
import type { SessionMessage } from "@/components/_global-ai-chat/session-types";

const PAGE = "?embed=1&ctx_path=%2Fu%2Fp%2F&ctx_title=first-study";
const OLD = {
  id: 5,
  title: "first-study",
  share_token: "00000000-0000-0000-0000-000000000005",
  is_shared: false,
};

/** The user's sessions and their messages, as the sessions API serves them. */
function serveSessions(): string[] {
  const asked: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      asked.push(url);
      if (url === "/apps/llm/api/sessions/") {
        return new Response(JSON.stringify({ sessions: [OLD] }));
      }
      return new Response(
        JSON.stringify({
          session_id: OLD.id,
          title: OLD.title,
          messages: [{ role: "user", text: "前の会話" }],
        }),
      );
    }),
  );
  return asked;
}

/** One page load of the panel: its sessions bar and what it opened. */
async function openPanel(): Promise<{ panel: SessionsPanel; opened: number[] }> {
  document.body.innerHTML = `
    <div class="stx-shell-ai-sessions-bar">
      <button class="stx-shell-ai-new-chat"></button>
      <div id="stx-shell-ai-sessions-list"></div>
    </div>`;
  const opened: number[] = [];
  const panel = new SessionsPanel();
  panel.init(
    document.getElementById("stx-shell-ai-sessions-list")!,
    (_messages: SessionMessage[], id: number) => opened.push(id),
    () => undefined,
  );
  // The sessions list, then the conversation it reopens (if any).
  for (let i = 0; i < 5; i++) await new Promise((resolve) => setTimeout(resolve, 0));
  return { panel, opened };
}

beforeEach(() => {
  window.history.replaceState({}, "", `/chat/${PAGE}`);
  window.localStorage.clear();
  window.sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("a new conversation in the agent panel", () => {
  it("reopens the page's conversation on a reload", async () => {
    // Arrange
    serveSessions();

    // Act
    const first = await openPanel();
    const reloaded = await openPanel();

    // Assert
    expect([first.opened, reloaded.opened, reloaded.panel.currentSessionId]).toEqual([
      [OLD.id],
      [OLD.id],
      OLD.id,
    ]);
  });

  it("goes on in another app of the project, not in another project", async () => {
    // Arrange
    serveSessions();
    const at = (app: string, project: string) =>
      window.history.replaceState(
        {},
        "",
        `/chat/?embed=1&ctx_path=%2Fapps%2F${app}%2F&project=lab%2F${project}`,
      );
    window.localStorage.setItem("stx-agent-conversation:@lab/genes", String(OLD.id));
    const opened: number[][] = [];

    // Act
    for (const [app, project] of [["scholar", "genes"], ["writer", "genes"], ["writer", "cells"]]) {
      at(app, project);
      opened.push((await openPanel()).opened);
    }

    // Assert
    expect(opened).toEqual([[OLD.id], [OLD.id], []]);
  });

  it("stays new and empty after 「新しい会話」 and a reload", async () => {
    // Arrange
    serveSessions();
    const first = await openPanel();

    // Act
    document.querySelector<HTMLButtonElement>(".stx-shell-ai-new-chat")!.click();
    const reloaded = await openPanel();

    // Assert
    expect([first.opened, reloaded.opened, reloaded.panel.currentSessionId]).toEqual([
      [OLD.id],
      [],
      null,
    ]);
  });
});
