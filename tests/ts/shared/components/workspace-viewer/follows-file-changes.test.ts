/**
 * The viewer follows live changes to the project's files.
 *
 * Seen in the browser check of operator request uid 3245 (2026-12-21): an
 * API agent moved README.md to docs/README.md; the tree and the Recent feed
 * showed it, but the viewer kept README.md open at a path that no longer
 * existed, and an edit to the open file was not shown.
 *
 * The page wiring (init.ts) runs for real against a real WorkspaceViewer;
 * fetch is a plain function serving the current file contents, no mocking
 * library.
 */

import { describe, it, expect, beforeAll, beforeEach, vi } from "vitest";

import {
  FILES_CHANGED_EVENT,
  type FsEvent,
} from "@/components/repo-monitor/types";
import { shownFileAction } from "@/components/workspace-viewer/_follow-changes";

const files: Record<string, string> = {};

function serve(url: string): Promise<Response> {
  const path = Object.keys(files).find((p) =>
    decodeURIComponent(url).includes(`/file-content/${p}?`),
  );
  return Promise.resolve(
    path === undefined
      ? new Response("not found", { status: 404 })
      : new Response(files[path], { status: 200 }),
  );
}

function change(event: FsEvent["event"], path: string): FsEvent {
  return { type: "fs_event", event, path, timestamp: "2026-12-21T09:40:21" };
}

/** Time for something that must NOT happen; what must happen is waited for. */
const settle = () => new Promise((r) => setTimeout(r, 30));
const until = (check: () => void) => vi.waitFor(check, { timeout: 4000 });

function page() {
  document.body.innerHTML = `
    <div id="ws-viewer-sidebar">
      <div id="ws-viewer-tabs"></div>
      <div id="ws-viewer-monaco"></div>
      <div id="ws-viewer-media"></div>
      <div id="ws-viewer-preview"></div>
      <div id="ws-viewer-empty"></div>
    </div>`;
  document.dispatchEvent(new Event("DOMContentLoaded"));
}

async function open(path: string) {
  document.dispatchEvent(new CustomEvent("file-open", { detail: { path } }));
  const text = files[path].trim().split("\n").pop()!.replace("# ", "");
  await until(() => expect(preview()).toContain(text));
}

async function announce(...changes: FsEvent[]) {
  document.dispatchEvent(
    new CustomEvent(FILES_CHANGED_EVENT, { detail: { changes } }),
  );
}

const shown = () =>
  document.getElementById("ws-viewer-sidebar")!.dataset.aiViewerActive ?? "";
const preview = () => document.getElementById("ws-viewer-preview")!.textContent;

describe("workspace viewer: follows live file changes", () => {
  beforeAll(async () => {
    globalThis.fetch = serve as typeof fetch;
    await import("@/components/workspace-viewer/init");
  });

  beforeEach(() => {
    localStorage.clear();
    for (const k of Object.keys(files)) delete files[k];
    files["README.md"] = "# Shared demo\n";
    files["notes.md"] = "# Notes\n\nfirst draft\n";
    page();
  });

  it("closes the shown file when an agent moves it away", async () => {
    // Arrange
    await open("README.md");
    files["docs/README.md"] = files["README.md"];
    delete files["README.md"];
    // Act
    await announce(change("delete", "README.md"), change("create", "docs/README.md"));
    // Assert
    await until(() => expect(shown()).toBe(""));
  });

  it("shows the new text when the shown file is edited", async () => {
    // Arrange
    await open("notes.md");
    files["notes.md"] = "# Notes\n\nedited by the agent\n";
    // Act
    await announce(change("modify", "notes.md"));
    // Assert
    await until(() => expect(preview()).toContain("edited by the agent"));
  });

  it("leaves the shown file alone when another file changes", async () => {
    // Arrange
    await open("notes.md");
    // Act
    await announce(change("delete", "README.md"));
    await settle();
    // Assert
    expect(shown()).toContain("notes.md");
  });
});

describe("shownFileAction decides from the last change to the shown file", () => {
  it.each([
    ["a deleted file closes", "a.md", [change("delete", "a.md")], "close"],
    ["a file in a deleted folder closes", "d/a.md", [change("delete", "d")], "close"],
    ["a watcher move closes", "a.md", [change("move", "a.md")], "close"],
    ["a modified file reloads", "a.md", [change("modify", "a.md")], "reload"],
    [
      "a file deleted then recreated reloads",
      "a.md",
      [change("delete", "a.md"), change("create", "a.md")],
      "reload",
    ],
    ["a sibling with a shared prefix is ignored", "ab.md", [change("delete", "a")], null],
    ["nothing shown, nothing to do", "", [change("delete", "a.md")], null],
  ] as const)("%s", (_name, file, changes, expected) => {
    // Arrange
    const batch = [...changes];
    // Act
    const action = shownFileAction(file, batch);
    // Assert
    expect(action).toBe(expected);
  });
});
