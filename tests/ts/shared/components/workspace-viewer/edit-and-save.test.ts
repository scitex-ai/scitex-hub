/**
 * A text file of one's own project is edited and saved in the viewer, and a file
 * that is no text says what can be done with it.
 *
 * `Editor` keeps a text and a version number as Monaco does.
 */

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { binaryBar, replaceFile } from "@/components/workspace-viewer/_BinaryBar";
import { Draft } from "@/components/workspace-viewer/_Draft";

class Editor {
  private text = "old";
  private version = 1;
  private changed: () => void = () => {};
  type(text: string): void {
    this.text = text;
    this.version += 1;
    this.changed();
  }
  getValue = (): string => this.text;
  getModel = () => ({ getAlternativeVersionId: () => this.version });
  onDidChangeModelContent(act: () => void): void {
    this.changed = act;
  }
  addCommand(): void {}
}

const FILE = { path: "notes.md", projectId: "7", text: "old" };

function opened(answer: object, status = 200) {
  const button = document.createElement("button");
  const sent: any[] = [];
  const draft = new Draft(button, async (_url, init) => {
    sent.push(JSON.parse(String(init.body)));
    return new Response(JSON.stringify(answer), { status });
  });
  const editor = new Editor();
  draft.open(editor, { ...FILE });
  return { button, draft, editor, sent };
}

beforeEach(() => {
  (window as any).monaco = { KeyMod: { CtrlCmd: 1 }, KeyCode: { KeyS: 2 } };
});

afterEach(() => {
  document.body.innerHTML = "";
});

describe("the Save button", () => {
  it("can be pressed once something was changed", () => {
    // Arrange
    const { button, editor } = opened({ success: true });
    const before = button.disabled;
    // Act
    editor.type("new");
    // Assert
    expect([before, button.disabled]).toEqual([true, false]);
  });

  it("sends the text, and the one it started from", async () => {
    // Arrange
    const { draft, editor, sent } = opened({ success: true });
    editor.type("new");
    // Act
    await draft.save();
    // Assert
    expect(sent).toEqual([
      { project_id: "7", path: "notes.md", content: "new", opened: "old" },
    ]);
  });

  it("leaves nothing unsaved after saving", async () => {
    // Arrange
    const { draft, editor } = opened({ success: true });
    editor.type("new");
    // Act
    await draft.save();
    // Assert
    expect(draft.changed).toBe(false);
  });

  it("keeps the text and says why when the server refuses", async () => {
    // Arrange
    const { draft, editor } = opened({ error: "It was changed." }, 409);
    editor.type("new");
    // Act
    await draft.save();
    // Assert
    expect([draft.changed, document.querySelector(".wft-notice")?.textContent]).toEqual([
      true,
      "It was changed.",
    ]);
  });
});

describe("a file that is no text", () => {
  const target = {
    path: "figures/a.png",
    owner: "ada",
    slug: "p",
    downloadUrl: "/d",
    canEdit: true,
    replaced: () => {},
  };

  it.each([
    [true, ["Download", "Replace"]],
    [false, ["Download"]],
  ])("offers what works (may edit: %s)", (canEdit, actions) => {
    // Arrange
    const file = { ...target, canEdit };
    // Act
    const bar = binaryBar(file);
    // Assert
    expect(
      [...bar.querySelectorAll(".ws-viewer-binary__action")].map((a) => a.textContent),
    ).toEqual(actions);
  });

  it.each([
    ["原稿.docx", ["Word: paste it", "Write a paper"]],
    ["figures/a.png", []],
  ])("says what Writer does with %s", (path, expected) => {
    // Arrange
    document.body.innerHTML =
      '<div data-write-here data-word-note="Word: paste it">' +
      '<a data-write-a-paper href="/apps/writer/"> Write a paper </a></div>';
    // Act
    const said = [...binaryBar({ ...target, path }).children].map((e) => e.textContent);
    // Assert
    expect(said.filter((text) => /Word|paper/.test(text ?? ""))).toEqual(expected);
  });

  it("is replaced under its own name", async () => {
    // Arrange
    const sent: FormData[] = [];
    const send = (async (_url: string, init: { body: FormData }) => {
      sent.push(init.body);
      return new Response(JSON.stringify({ success: true }));
    }) as unknown as typeof fetch;
    // Act
    await replaceFile(target, new File(["x"], "new.png"), send);
    // Assert
    expect(sent.map((f) => [f.get("path"), f.get("on_conflict")])).toEqual([
      ["figures/a.png", "replace"],
    ]);
  });

  it("is not replaced by another kind of file", async () => {
    // Arrange
    const send = (() => {
      throw new Error("nothing may be sent");
    }) as unknown as typeof fetch;
    // Act
    const wrong = await replaceFile(target, new File(["x"], "new.pdf"), send);
    // Assert
    expect(wrong).toBe("Choose a file of the same kind: .png");
  });
});
