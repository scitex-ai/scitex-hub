/**
 * File CRUD in the project tree, and 「初期状態に戻す」.
 *
 * - every delete asks first (once for a selection), in the page's language;
 * - each writable row offers its own new / rename / delete buttons, a
 *   read-only tree none;
 * - the pane header's New file / New folder create in the selected folder;
 * - the reset helpers call hub.projects.reset and forget the pane's
 *   conversations.
 */

import { afterEach, describe, expect, it, vi } from "vitest";

import { FileActions } from "@/components/workspace-files-tree/_handlers/FileActions";
import { TreeRenderer } from "@/components/workspace-files-tree/_TreeRenderer";
import {
  readTreeMessages,
  wireHeaderActions,
} from "@/components/workspace-files-tree/_ProjectTreeUI";
import {
  PANE_CONVERSATION_PREFIX,
  RESET_URL,
  callReset,
  forgetPaneConversations,
} from "@/components/workspace-files-tree/_ProjectReset";
import { PAGE_SESSION_PREFIX } from "@/components/_global-ai-chat/embed-conversation";
import type { TreeConfig, TreeItem } from "@/components/workspace-files-tree/types";

const baseConfig: TreeConfig = {
  mode: "hub",
  containerId: "t",
  ownerUsername: "alice",
  projectSlug: "lab",
  showFolderActions: true,
};

function actions(config: TreeConfig = baseConfig) {
  const state = { expand: vi.fn(), isExpanded: () => false } as any;
  return new FileActions(
    config,
    state,
    () => [],
    () => "csrf",
    () => {},
    () => {},
    async () => {},
  );
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
  document.body.innerHTML = "";
});

describe("delete asks first", () => {
  it("does not call the API when the user declines", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await actions().deleteFile("data/raw.csv");

    expect([confirm.mock.calls.length, fetchMock.mock.calls.length]).toEqual([
      1, 0,
    ]);
  });

  it("deletes once confirmed, with the page's translated question", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const fetchMock = vi.fn(async () => ({
      json: async () => ({ success: true }),
    }));
    vi.stubGlobal("fetch", fetchMock);
    const config = {
      ...baseConfig,
      messages: {
        confirmDeleteOne: "「{name}」を削除しますか？",
        confirmDeleteNote: "Git 履歴から復元できます。",
      },
    };

    await actions(config).deleteFile("data/raw.csv");

    expect([
      confirm.mock.calls[0][0],
      fetchMock.mock.calls[0][0],
      JSON.parse((fetchMock.mock.calls[0] as any)[1].body),
    ]).toEqual([
      "「raw.csv」を削除しますか？\n\nGit 履歴から復元できます。",
      "/alice/lab/api/files/delete/",
      { path: "data/raw.csv" },
    ]);
  });

  it("asks once for several items, naming the count", () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);

    const ok = actions().confirmDelete(["a.txt", "b.txt", "c/"]);

    expect([ok, confirm.mock.calls[0][0].split("\n")[0]]).toEqual([
      true,
      "Delete 3 items?",
    ]);
  });
});

describe("row buttons", () => {
  const folder: TreeItem = { name: "data", path: "data", type: "directory" } as any;
  const file: TreeItem = { name: "raw.csv", path: "data/raw.csv", type: "file" } as any;

  function render(config: TreeConfig, item: TreeItem): string[] {
    const renderer = new TreeRenderer(config, {} as any, {} as any);
    const html = (renderer as any).renderRowActions(item) as string;
    const box = document.createElement("div");
    box.innerHTML = html;
    return Array.from(box.querySelectorAll<HTMLElement>(".wft-action-btn")).map(
      (b) => b.dataset.action ?? "",
    );
  }

  it("a folder offers new file, new folder, rename and delete", () => {
    expect(render(baseConfig, folder)).toEqual([
      "new-file",
      "new-folder",
      "rename",
      "delete",
    ]);
  });

  it("a file offers rename and delete", () => {
    expect(render(baseConfig, file)).toEqual(["rename", "delete"]);
  });

  it("a read-only tree offers none", () => {
    expect(render({ ...baseConfig, readOnly: true }, folder)).toEqual([]);
  });
});

describe("pane header", () => {
  it("creates in the selected item's place", () => {
    document.body.innerHTML = `<div class="ws-worktree-pane">
      <button data-tree-header-action="new-folder"></button></div>`;
    const tree = {
      getSelectedPaths: () => ["data"],
      runAction: vi.fn(async () => {}),
    } as any;

    wireHeaderActions(document, () => tree);
    document.querySelector<HTMLButtonElement>("button")!.click();

    expect(tree.runAction.mock.calls).toEqual([["new-folder", "data"]]);
  });

  it("reads the translated texts from the mount", () => {
    const pane = document.createElement("div");
    pane.dataset.msgDelete = "削除";
    pane.dataset.msgConfirmDeleteMany = "{count} 個の項目を削除しますか？";

    expect(readTreeMessages(pane)).toEqual({
      delete: "削除",
      confirmDeleteMany: "{count} 個の項目を削除しますか？",
    });
  });
});

describe("reset to initial state", () => {
  it("posts to hub.projects.reset with an idempotency key", async () => {
    const fetchMock = vi.fn(async () => ({
      ok: true,
      statusText: "OK",
      json: async () => ({ data: { confirm_text: "このプロジェクトを…" } }),
    }));
    vi.stubGlobal("fetch", fetchMock);

    const answer = await callReset("alice/lab", { dry_run: true });

    const [url, init] = fetchMock.mock.calls[0] as any;
    expect([
      url,
      init.method,
      JSON.parse(init.body),
      Boolean(init.headers["Idempotency-Key"]),
      answer.data.confirm_text,
    ]).toEqual([
      RESET_URL,
      "POST",
      { project: "alice/lab", dry_run: true },
      true,
      "このプロジェクトを…",
    ]);
  });

  it("forgets only the pane's conversations", () => {
    localStorage.setItem(`${PANE_CONVERSATION_PREFIX}/alice/lab/`, "7");
    localStorage.setItem("scitex_ai_conversation@none", "[]");
    localStorage.setItem("unrelated", "keep");

    forgetPaneConversations();

    expect([
      PANE_CONVERSATION_PREFIX === PAGE_SESSION_PREFIX,
      localStorage.length,
      localStorage.getItem("unrelated"),
    ]).toEqual([true, 1, "keep"]);
  });
});
