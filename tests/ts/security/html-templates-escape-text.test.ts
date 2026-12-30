/**
 * Text goes into HTML source escaped, in every script and page that ships.
 *
 * A finding here means: escape the value with escapeHtml from
 * "@/utils/escape-html" (or set textContent). Only when the value cannot hold
 * text from a file, a person or a program, add it to html-templates.allowed.ts
 * under the reason that applies.
 */
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { scanPage, scanScript } from "../_helpers/html-templates";
import { ALLOWED } from "./html-templates.allowed";

const LEFT_OUT = /(?:^|\/)(?:node_modules|vendor|_sphinx_html|\.vite|dist|__pycache__)(?:\/|$)|\.min\.js$|\.d\.ts$/;

function shipped(folder: string): string[] {
  return readdirSync(folder, { withFileTypes: true }).flatMap((entry) => {
    const path = join(folder, entry.name);
    if (LEFT_OUT.test(path) || entry.isSymbolicLink()) return [];
    if (entry.isDirectory()) return shipped(path);
    return /\.(?:tsx?|m?js|html)$/.test(entry.name) ? [path] : [];
  });
}

const allowed = new Map<string, Set<string>>();
for (const { values } of ALLOWED) {
  for (const [path, expressions] of Object.entries(values)) {
    allowed.set(path, new Set([...(allowed.get(path) ?? []), ...expressions]));
  }
}

const files = ["apps", "src", "static", "templates"].flatMap(shipped);
const findings = files.flatMap((path) => {
  const source = readFileSync(path, "utf8");
  return (path.endsWith(".html") ? scanPage(source) : scanScript(source, path)).map((found) => ({ path, ...found }));
});

describe("shipped scripts and pages", () => {
  it("are all looked at", () => {
    expect(files.length).toBeGreaterThan(1000);
  });

  it("put no unescaped value into HTML", () => {
    const left = findings.filter(({ path, expression }) => !allowed.get(path)?.has(expression));
    expect(left.map(({ path, line, expression }) => `${path}:${line} ${expression}`)).toEqual([]);
  });

  it("have no left-over exception", () => {
    const seen = new Set(findings.map(({ path, expression }) => `${path} ${expression}`));
    const unused = [...allowed].flatMap(([path, all]) => [...all].map((e) => `${path} ${e}`)).filter((e) => !seen.has(e));
    expect(unused).toEqual([]);
  });
});

describe("the check itself", () => {
  const found = (code: string) => scanScript(code).map(({ expression }) => expression);

  it.each([
    ["el.innerHTML = `<b>${name}</b>`", ["name"]],
    ["el.innerHTML = '<b>' + file.name + '</b>'", ["file.name"]],
    ["el.innerHTML += `<b>${ok ? 'x' : name}</b>`", ["name"]],
    ["el.outerHTML = data.text", ["data.text"]],
    ["el.insertAdjacentHTML('beforeend', `<i>${a.b}</i>`)", ["a.b"]],
    ["document.write(`<p>${text}</p>`)", ["text"]],
    ["const rows = list.map((r) => `<li>${r.name}</li>`).join('')", ["r.name"]],
    ["function row(t: string) { return `<td title=\"${t}\">x</td>`; }", ["t"]],
    ["let h = '<p>'; h += `<u>${v}</u>`; el.innerHTML = h", ["v"]],
    ["const label = item.title; el.innerHTML = `<b>${label}</b>`", ["label"]],
    ["el.innerHTML = '<b>x</b>'.replace('x', name)", ["'<b>x</b>'.replace('x', name)"]],
  ])("finds the value in %s", (code, expressions) => {
    expect(found(code)).toEqual(expressions);
  });

  it.each([
    "el.innerHTML = `<b>${escapeHtml(name)}</b>`",
    "el.innerHTML = '<b>x</b>'",
    "el.innerHTML = `<b>${names.length}</b>`",
    "const icon = big ? 'fa-a' : 'fa-b'; el.innerHTML = `<i class=\"${icon}\"></i>`",
    "el.innerHTML = DOMPurify.sanitize(text)",
    "el.textContent = `<b>${name}</b`",
    "const message = `${count} files in ${folder}`",
    "function f(n: number) { el.innerHTML = `<b>${n}</b>`; }",
  ])("accepts %s", (code) => {
    expect(found(code)).toEqual(code.startsWith("el.textContent") ? ["name"] : []);
  });

  it("reads the scripts of a page at their lines", () => {
    const page = "<p>\n<script>\n  el.innerHTML = `<b>${name}</b>`;\n</script>\n<script type=\"application/json\">{}</script>";
    expect(scanPage(page)).toEqual([{ line: 3, expression: "name" }]);
  });
});
