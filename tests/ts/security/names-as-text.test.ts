/** Names and messages that come from files, people or programs are shown as text. */
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CsvViewer } from "@console_app/_workspace/editor/viewers/CsvViewer";
import { ImageViewer } from "@console_app/_workspace/editor/viewers/ImageViewer";
import { PdfViewer } from "@console_app/_workspace/editor/viewers/PdfViewer";
import { renderWithPathLinks } from "@console_app/_path-linker";
import { drawing } from "@public_app/tools/_viewer-utils";
import { createResultCard } from "@scholar_app/search/_result-card";
import { LibraryRenderers } from "@scholar_app/library/_renderers";
import { CitationRenderer } from "@writer_app/modules/_citations-panel/citation-renderer";
import { renderMarkdown } from "@/components/workspace-viewer/_MarkdownPreview";
import { DataTableManager } from "@/components/data-table/index";
import { TreeRenderer } from "@/components/workspace-files-tree/_TreeRenderer";
import { renderMarkdown as renderAnswer } from "@/components/_global-ai-chat/markdown-render";
import { renderSkills } from "@/components/_global-ai-chat/config-skills";
import { buildModuleIconHtml } from "@/utils/module-icon";

const NAMES = ["<img src=x onerror=f()>.csv", "</small><b id=brought>x</b>", "a & b.png"];

afterEach(() => {
  delete (window as { pdfjsLib?: unknown }).pdfjsLib;
  document.body.innerHTML = "";
});

describe("a file that cannot be loaded", () => {
  it.each(NAMES)("names %s in the picture view", (name) => {
    const wrapper = document.createElement("div");
    new ImageViewer().display(wrapper, name, "blob:none");
    wrapper.querySelector("img")!.dispatchEvent(new Event("error"));
    expect([wrapper.querySelector("small")?.textContent, wrapper.querySelectorAll("img, b").length]).toEqual([name, 1]);
  });

  it.each(NAMES)("names %s in the table view", async (name) => {
    // The page has no server here, so the table's request fails by itself.
    const wrapper = document.createElement("div");
    await new CsvViewer().display(wrapper, name);
    expect([wrapper.querySelector("small")?.textContent, wrapper.querySelector("img, b")]).toEqual([name, null]);
  });

  it.each(NAMES)("names %s in the PDF view", async (name) => {
    (window as { pdfjsLib?: unknown }).pdfjsLib = {
      getDocument: () => ({ promise: Promise.reject(new Error("not a PDF")) }),
    };
    const wrapper = document.createElement("div");
    new PdfViewer().display(wrapper, name, "blob:none");
    await vi.waitFor(() => expect(wrapper.querySelector("small")).not.toBeNull());
    expect([wrapper.querySelector("small")?.textContent, wrapper.querySelector("img, b")]).toEqual([name, null]);
  });
});

/** Attributes that start a program, and addresses that would. */
function active(root: ParentNode): string[] {
  return [...root.querySelectorAll("*")].flatMap((element) =>
    [...element.attributes]
      .filter(({ name, value }) => /^on/i.test(name) || /^\s*(?:javascript|vbscript|data:text)/i.test(value))
      .map(({ name, value }) => `${element.tagName} ${name}=${value}`),
  );
}
const page = (html: string): HTMLElement => {
  const root = document.createElement("div");
  root.innerHTML = html;
  return root;
};
const QUOTED = 'a" onmouseover="f()" b="';
const TAGGED = "<img src=x onerror=f()>";

describe("text of files, papers and people", () => {
  it.each([QUOTED, TAGGED])("a folder called %s stays a folder in the tree", (name) => {
    const state = { isExpanded: () => true, getSelected: () => null, isTarget: () => false };
    const filter = { isHidden: () => false, isDisabled: () => false, isInactive: () => false };
    const tree = new TreeRenderer({ mode: "all" } as never, state as never, filter as never);
    const file = { name, path: `${name}/${name}`, type: "file" };
    const folder = { name, path: name, type: "directory", children: [file] };
    const root = page((tree as never as { renderItems(items: unknown[], level: number): string }).renderItems([folder], 0));
    expect([active(root), root.querySelector(".wft-folder .wft-name")?.textContent, root.querySelectorAll("img").length])
      .toEqual([[], name, 0]);
  });

  it("a table shows its columns and cells as text", () => {
    document.body.innerHTML = '<div id="table"></div>';
    const table = new DataTableManager({ container: document.getElementById("table")!, readOnly: false } as never);
    table.loadFromCSVContent(`${TAGGED},b\n${TAGGED},"a"" onclick=""f()"\n`, "a.csv");
    table.renderEditableDataTable();
    const cells = [...document.querySelectorAll("tbody .cell-text")].map((cell) => cell.textContent);
    expect([active(document.body), document.querySelectorAll("img").length, cells]).toEqual([[], 0, [TAGGED, 'a" onclick="f()']]);
  });

  it("a search result keeps its fields as text and opens web addresses only", () => {
    const field = `${QUOTED}${TAGGED}`;
    const card = createResultCard({
      id: "1", title: field, authors: field, journal: field, abstract: field, year: field, doi: field,
      source: field, pmid: field, arxivId: field, externalUrl: "javascript:f()",
    } as never);
    expect([active(card), card.querySelectorAll("img").length, card.querySelector(".result-title a")?.getAttribute("href")])
      .toEqual([[], 0, "#"]);
  });

  it("a paper's title keeps its italics and nothing else", () => {
    expect([
      LibraryRenderers.sanitizeHtml(`<i class="x" onclick="f()">E. coli</i> CO<sub>2</sub> &lt;b&gt;bold&lt;/b&gt;`),
      LibraryRenderers.sanitizeHtml(`${TAGGED}<u>kept</u>`),
    ]).toEqual(["<i>E. coli</i> CO<sub>2</sub> <b>bold</b>", "kept"]);
  });

  it("a reference shows its fields as text and links web addresses only", () => {
    document.body.innerHTML = '<div id="citations-cards-container"></div>';
    const paper = (url: string) => ({ key: QUOTED, title: TAGGED, year: TAGGED, journal: TAGGED, authors: [TAGGED], url });
    new CitationRenderer().renderCitations([paper("javascript:f()"), paper("https://example.org/a")] as never);
    const links = [...document.querySelectorAll(".citation-url a")].map((a) => a.getAttribute("href"));
    expect([active(document.body), document.querySelectorAll("img").length, links]).toEqual([[], 0, ["https://example.org/a"]]);
  });

  it("a path in a program's output is a link to the file", () => {
    const root = page(renderWithPathLinks("see ./out/a.csv", QUOTED, "lab"));
    const link = root.querySelector("a")!;
    expect([active(root).filter((a) => !a.includes("onclick=event.preventDefault(); window.location.href=this.href;")), link.getAttribute("href")?.startsWith(`/${QUOTED}/lab/blob/`)])
      .toEqual([[], true]);
  });

  it("a skill and an icon are named as text", () => {
    const skills = { [QUOTED]: { display_name: TAGGED, capabilities: [TAGGED], page_patterns: [TAGGED] } };
    const root = page(renderSkills(skills as never, "/", {}) + buildModuleIconHtml({ icon: QUOTED }));
    expect([active(root).filter((a) => !a.includes("stopPropagation")), root.querySelectorAll("img").length]).toEqual([[], 0]);
  });
});

describe("a Markdown file", () => {
  it.each([
    "![[b](x)](http://x/onerror=f`1`//)",
    "[![b](x)](http://x/onerror=f`1`//)",
    "![`a`](x.png)",
    "[`a`](http://x/`onclick=f`)",
    "![a](x.png\" onerror=\"f())",
    "\u00000\u0000 ![a](b) \u00001\u0000",
    TAGGED,
  ])("never makes an attribute out of %s", (source) => {
    const root = page(renderMarkdown(source, "1"));
    const names = [...root.querySelectorAll("*")].flatMap((e) => [...e.attributes].map((a) => a.name));
    const known = ["class", "src", "alt", "loading", "href", "target", "rel"];
    expect([active(root), names.filter((name) => !known.includes(name))]).toEqual([[], []]);
  });

  it("keeps links, badges, emphasis and names with underscores", () => {
    expect([
      page(renderMarkdown("[![build](https://a.org/b.svg)](https://a.org/ci)", "1")).querySelector("a[href='https://a.org/ci'] > img")?.getAttribute("alt"),
      page(renderMarkdown("[**bold** text](https://a.org)", "1")).querySelector("a > strong")?.textContent,
      page(renderMarkdown("![f](my_long_name.png)", "1")).querySelector("img")?.getAttribute("src"),
      page(renderMarkdown("a `code` and *b*", "1")).querySelector("p")?.innerHTML,
    ]).toEqual([
      "build", "bold", "/api/workspace/file-content/my_long_name.png?project_id=1&raw=true",
      'a <code class="md-inline-code">code</code> and <em>b</em>',
    ]);
  });
});

describe("a drawing read from a file", () => {
  const svg = (inside: string) => `<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 9 9">${inside}</svg>`;
  const shown = (inside: string) => {
    const root = document.createElement("div");
    root.replaceChildren(drawing(svg(inside)));
    return root;
  };

  it("keeps its size, shapes, styles and letters", () => {
    const root = shown('<style>.a{fill:red}</style><defs><path id="g" d="M0 0"/></defs><use xlink:href="#g" x="1"/><path class="a" d="M1 1"/>');
    expect([root.querySelector("svg")?.getAttribute("viewBox"), root.querySelectorAll("path, use, style").length]).toEqual(["0 0 9 9", 4]);
  });

  it("has no scripts, handlers or parts from elsewhere", () => {
    const root = shown('<script>f()</script><path onload="f()" d="M0 0"/><a href="javascript:f()"><text>x</text></a><use href="https://example.org/a.svg#b"/><foreignObject><img src="x" onerror="f()"></foreignObject>');
    expect([active(root), root.querySelectorAll("script, use, img").length]).toEqual([[], 0]);
  });
});

describe("an answer of the chat", () => {
  // The Markdown reader the pages load, as shipped.
  const marked = { exports: {} as Record<string, unknown> };
  new Function("module", "exports", readFileSync("static/vendor/markdown/marked-11.1.1.min.js", "utf8"))(marked, marked.exports);

  const answer = (source: string): HTMLElement => {
    (globalThis as { marked?: unknown }).marked = marked.exports;
    return page(renderAnswer(source));
  };

  it.each([
    TAGGED,
    "[a](javascript:f())",
    "[a](java&#115;cript:f())",
    "<a href='javascript:f()'>x</a>",
    "<svg><script>f()</script></svg>",
    "<iframe srcdoc='<script>f()</script>'></iframe>",
    "<math><mtext><table><mglyph><style><img src=x onerror=f()>",
    'www.a.org/"onmouseover=f()',
    "<form action=/x><button>k</button></form>",
  ])("starts no program from %s", (source) => {
    const root = answer(source);
    expect([active(root), root.querySelectorAll("script, iframe, form, button, svg, style").length]).toEqual([[], 0]);
  });

  it("is read as Markdown", () => {
    expect(answer("**a** [b](https://a.org/c)").querySelector("p")?.innerHTML).toBe('<strong>a</strong> <a href="https://a.org/c">b</a>');
  });
});
