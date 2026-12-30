/** A file may be called anything; its name must stay text wherever a page shows it. */
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { errorText, escapeHtml } from "@/utils/escape-html";
import { BinaryPlaceholder } from "@/components/media-viewer/_BinaryPlaceholder";
import { ImageViewer } from "@/components/media-viewer/_ImageViewer";
import { DataTableManager } from "@/components/data-table/DataTableManager";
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

describe("errorText", () => {
  it.each([[new Error("a"), "a"], [{ str: "Parse error on line 2" }, "Parse error on line 2"], ["b", "b"], [null, "null"]])("%o reads %s", (error, text) => {
    expect(errorText(error)).toBe(text);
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

describe("a table shown from a CSV file", () => {
  function shown(csv: string): HTMLElement {
    document.body.innerHTML = '<div id="t"></div>';
    const table = new DataTableManager({ container: "#t", readOnly: true });
    table.loadFromCSVContent(csv, "a.csv");
    table.renderEditableDataTable();
    return document.getElementById("t")!;
  }

  it("keeps markup in cells and headers as text", () => {
    const root = shown("<img src=x onerror=f()>,b\n<img src=x onerror=f()>,<b y=1>z</b>\n");
    expect(brought(root)).toEqual([]);
  });

  const CELLS = ["<0.001", "a & b", "2026-01-01", "3 mg", "007", "1.50", "0.00001", "1e-5", "-2.5", "123456789012345678901"];

  it("shows every cell exactly as written", () => {
    const root = shown(`${CELLS.map((_, i) => `c${i}`).join(",")}\n${CELLS.join(",")}\n`);
    expect([...root.querySelectorAll("tbody td")].map((cell) => cell.textContent)).toEqual(CELLS);
  });

  it("gives back the same file", () => {
    const csv = `${CELLS.map((_, i) => `c${i}`).join(",")},"Dose, mg",__proto__\n${CELLS.join(",")},"say ""a""",9`;
    document.body.innerHTML = '<div id="t"></div>';
    const table = new DataTableManager({ container: "#t", readOnly: true });
    table.loadFromCSVContent(csv, "a.csv");
    expect(table.exportToCSV().trim()).toEqual(csv);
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
