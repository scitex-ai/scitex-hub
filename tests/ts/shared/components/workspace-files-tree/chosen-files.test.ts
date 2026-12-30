/**
 * Files and folders a person chose or dropped, and where they go.
 */

import { afterEach, describe, expect, it } from "vitest";

import {
  filesOfDrop,
  meant,
  placeOf,
} from "@/components/workspace-files-tree/_handlers/ChosenFiles";
import { showTreeMessage } from "@/components/workspace-files-tree/_handlers/TreeMessageHandler";
import { wireAddFiles } from "@project_app/repository/add_files";

/** A file as a folder input gives it. */
function inFolder(place: string): File {
  const file = new File(["x"], place.split("/").pop()!);
  Object.defineProperty(file, "webkitRelativePath", { value: place });
  return file;
}

type Tree = { [name: string]: Tree | null };

/** A dropped entry; `readEntries` answers in parts, as browsers do. */
function entry(name: string, inside: Tree | null): any {
  if (inside === null) {
    return {
      name,
      isFile: true,
      isDirectory: false,
      file: (done: (file: File) => void) => done(new File(["x"], name)),
    };
  }
  return {
    name,
    isFile: false,
    isDirectory: true,
    createReader: () => {
      const left = Object.entries(inside).map(([n, t]) => entry(n, t));
      return { readEntries: (done: (some: any[]) => void) => done(left.splice(0, 1)) };
    },
  };
}

function drop(tree: Tree): DataTransfer {
  const files = Object.keys(tree).map((name) => new File(["x"], name));
  const items = Object.entries(tree).map(([name, inside]) => ({
    kind: "file",
    webkitGetAsEntry: () => entry(name, inside),
  }));
  return { files, items, types: ["Files"] } as unknown as DataTransfer;
}

afterEach(() => {
  document.body.innerHTML = "";
});

describe("chosen files", () => {
  it("keep their place in the folder that was chosen", () => {
    // Arrange
    const file = inFolder("paper/figures/a.png");
    // Act
    const place = placeOf(file);
    // Assert
    expect(place).toBe("paper/figures/a.png");
  });

  it("come without a repository's records and the system's files", () => {
    // Arrange
    const files = ["p/a.tex", "p/.git/config", "p/.DS_Store"].map(inFolder);
    // Act
    const kept = meant(files).map(placeOf);
    // Assert
    expect(kept).toEqual(["p/a.tex"]);
  });
});

describe("dropped files", () => {
  it("come with everything in a dropped folder", async () => {
    // Arrange
    const data = drop({
      "notes.md": null,
      paper: { "main.tex": null, figures: { "a.png": null, "b.png": null } },
    });
    // Act
    const files = await filesOfDrop(data);
    // Assert
    expect(files.map(placeOf)).toEqual([
      "notes.md",
      "paper/main.tex",
      "paper/figures/a.png",
      "paper/figures/b.png",
    ]);
  });
});

describe("the repository screen", () => {
  it("adds what is dropped on the list to the open folder", async () => {
    // Arrange
    document.body.innerHTML = `<div class="browse-container"><div data-add-files
      data-owner="ada" data-slug="p" data-folder="data"></div></div>`;
    const list = document.querySelector<HTMLElement>(".browse-container")!;
    const sent: string[] = [];
    const real = globalThis.fetch;
    globalThis.fetch = (async (_url: string, init: { body: FormData }) => {
      if (init.body.get("file")) sent.push(String(init.body.get("path")));
      return new Response(JSON.stringify({ success: true }));
    }) as unknown as typeof fetch;
    const reloaded = new Promise<void>((done) =>
      wireAddFiles(list.querySelector("[data-add-files]")!, list, done),
    );
    const event = new Event("drop", { bubbles: true, cancelable: true });
    Object.defineProperty(event, "dataTransfer", { value: drop({ raw: { "a.csv": null } }) });
    // Act
    list.dispatchEvent(event);
    await reloaded;
    globalThis.fetch = real;
    // Assert
    expect(sent).toEqual(["data/raw/a.csv"]);
  });
});

describe("what the file tree says", () => {
  it("is on the page, the latest only", () => {
    // Arrange
    showTreeMessage("Uploading", "info");
    // Act
    showTreeMessage("Added", "success");
    // Assert
    expect(
      [...document.querySelectorAll(".wft-notice")].map((n) => n.textContent),
    ).toEqual(["Added"]);
  });
});
