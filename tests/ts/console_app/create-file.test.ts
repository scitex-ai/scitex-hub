/** "New file" in the console never empties a file that is there. */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { FileOperations } from "../../../apps/workspace/console_app/static/console_app/ts/_workspace/files/FileOperations";

const PROJECT = { id: 7, name: "P", owner: "hanako", slug: "p" };

/** A project folder behind the Hub's two addresses: one creates, one saves. */
function hub(files: Map<string, string>) {
  return async (url: string, init: RequestInit) => {
    const { path, content } = JSON.parse(String(init.body));
    if (url === "/hanako/p/api/files/create/") {
      if (files.has(path)) {
        return Response.json({ success: false, code: "exists" }, { status: 400 });
      }
      files.set(path, content);
      return Response.json({ success: true });
    }
    files.set(path, content);
    return Response.json({ success: true });
  };
}

describe("a new file in the console", () => {
  let files: Map<string, string>;
  let operations: FileOperations;

  beforeEach(() => {
    files = new Map([["notes.md", "my work"]]);
    vi.stubGlobal("fetch", hub(files));
    document.body.innerHTML = "";
    document.documentElement.lang = "en";
    operations = new FileOperations({ currentProject: PROJECT, csrfToken: "x" });
  });

  afterEach(() => vi.unstubAllGlobals());

  it("is made when the name is free", async () => {
    expect(await operations.createFile("new.md")).toBe(true);
    expect(files.get("new.md")).toBe("");
  });

  it("leaves a file with that name as it is", async () => {
    expect(await operations.createFile("notes.md")).toBe(false);
    expect(files.get("notes.md")).toBe("my work");
  });

  it.each([
    ["en", "already there"],
    ["ja", "同じ名前のファイルがあります"],
  ])("says so (%s)", async (lang, words) => {
    document.documentElement.lang = lang;
    await operations.createFile("notes.md");
    expect(document.body.textContent).toContain(words);
  });
});
