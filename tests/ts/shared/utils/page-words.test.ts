/** Words of the file menu and of the AI's steps in the page's language. */
import { afterEach, describe, expect, it } from "vitest";

import { appendToolTags, markToolStatus } from "@/components/_global-ai-chat/tool-tags";
import { buildFileMenuItems } from "@/components/workspace-files-tree/_handlers/ContextMenuItems";
import { word } from "@/utils/page-words";

function state(words: Record<string, string>): void {
  document.body.innerHTML = `<script id="stx-page-words" type="application/json">${JSON.stringify(words)}</script>`;
}

const labels = (n: number): string[] =>
  buildFileMenuItems(n, false, "a.txt", true, true, true).map((item) => item.label);

afterEach(() => {
  document.body.innerHTML = "";
});

describe("page words", () => {
  it("shows a word in the page's language", () => {
    state({ Cut: "切り取り" });
    expect(word("Cut")).toBe("切り取り");
  });

  it("stays English for a word the page does not state", () => {
    state({ Cut: "切り取り" });
    expect(word("constructor")).toBe("constructor");
  });

  it("stays English on a page without words", () => {
    expect(labels(1)).toContain("Rename");
  });

  it("puts the number of files behind the translated word", () => {
    state({ Delete: "削除" });
    expect(labels(3)).toContain("削除 (3)");
  });

  it("says in the page's language how a step ended", () => {
    state({ done: "完了" });
    const bubble = document.createElement("div");
    appendToolTags(bubble, ["ファイルを作る"]);
    markToolStatus(bubble, "ファイルを作る", "ok", 1200);
    expect(bubble.querySelector(".stx-shell-ai-tool-tag")?.textContent).toBe(
      "ファイルを作る · 完了 1.2 s",
    );
  });
});
