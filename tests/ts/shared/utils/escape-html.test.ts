/** A file may be called anything; its name must stay text wherever a page shows it. */
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { escapeHtml } from "@/utils/escape-html";
import { BinaryPlaceholder } from "@/components/media-viewer/_BinaryPlaceholder";
import { ImageViewer } from "@/components/media-viewer/_ImageViewer";
import { buildTreeHTML } from "@project_app/shared/file-tree";
import { buildCodeTreeHTML } from "@console_app/_file-tree-builder";

const NAMES = [
  "<img src=x onerror=f()>.pdf",
  'x" onmouseover="f()" y="',
  "x');f();//",
  "x&#39;-f()-&#39;",
];
const config = { getFileUrl: () => "about:blank" } as never;

/** Elements and attributes that only the file's name could have brought in. */
function brought(root: Element): string[] {
  const found: string[] = [];
  for (const element of root.querySelectorAll("*")) {
    if (element.getAttribute("src") === "x") found.push(element.outerHTML);
    for (const { name, value } of element.attributes) {
      if (name === "onmouseover" || name === "onerror" || name === "y") found.push(name);
      if (name === "onclick" && value.includes("f()")) found.push(value);
    }
  }
  return found;
}

describe("escapeHtml", () => {
  it.each(NAMES)("keeps %s as text in content and in an attribute", (name) => {
    const root = document.createElement("div");
    root.innerHTML = `<b title="${escapeHtml(name)}">${escapeHtml(name)}</b>`;
    const shown = root.firstElementChild!;
    expect([shown.getAttribute("title"), shown.innerHTML === "" ? "" : shown.textContent]).toEqual([name, name]);
  });
});

describe("a page that shows a hostile file name", () => {
  it.each(NAMES)("viewers: %s", (name) => {
    const root = document.createElement("div");
    new BinaryPlaceholder(config).render(root, `d/${name}`);
    new ImageViewer(config).render(root, `d/${name}`);
    expect(brought(root)).toEqual([]);
  });

  it.each(NAMES)("file trees: %s", (name) => {
    const folder = {
      type: "directory" as const, name, path: `d/${name}`, is_symlink: true, symlink_target: name,
      children: [{ type: "file" as const, name, path: `d/${name}/${name}`, is_symlink: true, symlink_target: name }],
    };
    const root = document.createElement("div");
    root.innerHTML = buildTreeHTML([folder], "u", "p") + buildCodeTreeHTML([folder], "u", "p");
    expect(brought(root)).toEqual([]);
  });
});

describe("diagram viewers", () => {
  it.each([
    "static/shared/ts/components/workspace-viewer/viewers/MermaidViewer.ts",
    "static/shared/ts/components/media-viewer/_MermaidViewer.ts",
    "apps/workspace/console_app/static/console_app/ts/_workspace/editor/viewers/MermaidViewer.ts",
    "apps/infra/public_app/static/public_app/ts/tools/render-mmd.ts",
    "static/shared/ts/components/workspace-viewer/viewers/GraphvizViewer.ts",
    "static/shared/ts/components/media-viewer/_GraphvizViewer.ts",
  ])("%s neither trusts the file nor inserts it as HTML", (path) => {
    const source = readFileSync(path, "utf8");
    expect(source).not.toMatch(/securityLevel: "loose"|\$\{code\}|wrapper\.innerHTML = svg/);
  });
});
