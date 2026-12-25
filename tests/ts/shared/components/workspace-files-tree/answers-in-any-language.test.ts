/**
 * The answers of the project's API are sentences in the reader's language, so
 * the file tree goes by `code` and by separate fields, never by the words.
 */

import { afterEach, describe, expect, it, vi } from "vitest";

import { ClipboardHandler } from "@/components/workspace-files-tree/_handlers/ClipboardHandler";
import { FileActions } from "@/components/workspace-files-tree/_handlers/FileActions";
import { GitActions } from "@/components/workspace-files-tree/_handlers/GitActions";
import type { TreeConfig } from "@/components/workspace-files-tree/types";

const config: TreeConfig = {
  mode: "hub",
  containerId: "t",
  ownerUsername: "alice",
  projectSlug: "lab",
};

const TAKEN = { success: false, code: "exists", error: "この名前は使えません。" };

/** Answers like the server; keeps the bodies it was sent. */
function server(...answers: unknown[]): any[] {
  const sent: any[] = [];
  vi.stubGlobal("fetch", async (_url: string, init: { body: string }) => {
    sent.push(JSON.parse(init.body));
    return { json: async () => answers.shift() };
  });
  return sent;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("a name that is taken", () => {
  it("makes a new file try the next name", async () => {
    const sent = server(TAKEN, { success: true });
    const state = { expand: () => {}, isExpanded: () => false } as any;
    const actions = new FileActions(
      config,
      state,
      () => [],
      () => "csrf",
      () => {},
      () => {},
      async () => {},
    );

    await (actions as any).performCreate("data", "a.txt", "file");

    expect([sent.length, sent[0].path === sent[1].path]).toEqual([2, false]);
  });

  it.each(["performCopy", "performMove"])(
    "makes %s try the next name",
    async (action) => {
      server(TAKEN, { success: true });
      const handler = Object.create(ClipboardHandler.prototype) as any;
      handler.config = config;
      handler.getCsrfToken = () => "csrf";

      const path = await handler[action]("a.txt", "data/a.txt");

      expect(path).toBe("data/a (1).txt");
    },
  );
});

describe("a commit whose push failed", () => {
  it("shows why, as an error", async () => {
    server({
      success: true,
      message: "Committed: x",
      push_error: "先にプルしてください。",
    });
    const shown: string[][] = [];
    const git = new GitActions(
      config,
      () => "csrf",
      async () => {},
      (message, type) => shown.push([message, type]),
    );

    await git.commit("x", true);

    expect(shown).toEqual([["Committed: x 先にプルしてください。", "error"]]);
  });
});
