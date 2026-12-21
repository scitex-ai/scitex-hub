/**
 * A terminal never starts a stopped workspace by itself.
 *
 * The server closes a terminal on a stopped workspace with 4409. Every
 * terminal client must then stop reconnecting (a reconnect on every page was
 * what restarted the billed environment after the idle stop, Stop or Delete)
 * and offer the user's explicit start instead. A session that ended by itself
 * is not restarted automatically either.
 */

import { describe, expect, it } from "vitest";

import {
  nextReconnectDelay,
  startOnEnter,
  stoppedReconnectMessage,
  WORKSPACE_STOPPED_CLOSE_CODE,
} from "@/components/_global-ai-chat/console-reconnect-policy";
import {
  classifyCloseCode,
  WORKSPACE_STOPPED_CLOSE_CODE as PTY_STOPPED_CLOSE_CODE,
} from "../../../apps/workspace/console_app/static/console_app/ts/_close-codes";
import { handleSessionStateMessage } from "../../../apps/workspace/console_app/static/console_app/ts/_pty-session-state";

/** A hand-rolled terminal: records its data listeners, types on demand. */
class TypingTerminal {
  private listeners: Array<((data: string) => void) | null> = [];

  onData(cb: (data: string) => void): { dispose(): void } {
    const index = this.listeners.push(cb) - 1;
    return { dispose: () => (this.listeners[index] = null) };
  }

  type(data: string): void {
    for (const cb of [...this.listeners]) cb?.(data);
  }
}

describe("the stopped-workspace close code", () => {
  it("is the same in the project terminal and the AI console", () => {
    expect(PTY_STOPPED_CLOSE_CODE).toBe(WORKSPACE_STOPPED_CLOSE_CODE);
  });

  it("stops the AI console from reconnecting", () => {
    expect(nextReconnectDelay(WORKSPACE_STOPPED_CLOSE_CODE, 0)).toBeNull();
  });

  it("stops the project terminal from reconnecting", () => {
    const event = new CloseEvent("close", { code: WORKSPACE_STOPPED_CLOSE_CODE });
    expect(classifyCloseCode(event).reconnect).toBe(false);
  });

  it("tells the AI console user how to start the workspace", () => {
    expect(stoppedReconnectMessage(WORKSPACE_STOPPED_CLOSE_CODE)).toBe(
      "Your SciTeX Workspace is stopped. Press Enter to start it.",
    );
  });
});

describe("startOnEnter", () => {
  it("starts when the user presses Enter", () => {
    const terminal = new TypingTerminal();
    const starts: string[] = [];
    startOnEnter(terminal, () => starts.push("start"));
    terminal.type("\r");
    expect(starts).toEqual(["start"]);
  });

  it("does not start on other keys", () => {
    const terminal = new TypingTerminal();
    const starts: string[] = [];
    startOnEnter(terminal, () => starts.push("start"));
    terminal.type("ls");
    expect(starts).toEqual([]);
  });

  it("starts only once", () => {
    const terminal = new TypingTerminal();
    const starts: string[] = [];
    startOnEnter(terminal, () => starts.push("start"));
    terminal.type("\r");
    terminal.type("\r");
    expect(starts).toEqual(["start"]);
  });
});

describe("a session that ended by itself", () => {
  const ended = () => {
    const written: string[] = [];
    const overlays: string[] = [];
    handleSessionStateMessage(
      { state: "allocation_dead", reason: "time limit reached" },
      { write: (text: string) => written.push(text) },
      {
        hideRestartOverlay: () => undefined,
        showRestartOverlay: (reason: string) => overlays.push(reason),
      },
    );
    return { written: written.join(""), overlays };
  };

  it("offers Restart", () => {
    expect(ended().overlays).toEqual(["Session ended: time limit reached"]);
  });

  it("does not promise an automatic reconnect", () => {
    expect(ended().written).not.toMatch(/automatically/i);
  });
});
