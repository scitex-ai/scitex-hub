/**
 * Every-page bundles must not statically pull in the Monaco editor.
 *
 * UX audit 2026-12-04 (M7): signup, login and settings each downloaded the
 * 3 MB Monaco chunk (`editor.main` behind `_MonacoLoader`) plus ~148 KB of
 * editor CSS, because `shared/workspace-viewer-init` -- included on every
 * full-shell page by global_body_scripts.html -- reached `@/_lib/monaco-init`
 * through a STATIC import. Measured on a local build of the global entries:
 * 3.57 MB of statically-loaded JS before, 0.49 MB after making that import
 * dynamic.
 *
 * This walks the static-import graph (dynamic `import()` is what we want and
 * is not followed) from every vite entry the global base templates include,
 * and fails if any path reaches Monaco. It reads source, so it runs without
 * a frontend build.
 */
import * as fs from "fs";
import * as path from "path";
import { describe, expect, it } from "vitest";
import { getEntryPoints } from "../../../vite.entries";

const ROOT = path.resolve(__dirname, "../../..");
const SHARED = path.join(ROOT, "static/shared/ts");
const MONACO = /monaco-init|_MonacoLoader|^monaco-editor/;

function globalEntryNames(): string[] {
  const dir = path.join(ROOT, "templates/global_base_partials");
  const files = fs
    .readdirSync(dir)
    .filter((f) => f.endsWith(".html"))
    .map((f) => path.join(dir, f));
  files.push(path.join(ROOT, "templates/global_base.html"));
  const names = new Set<string>();
  for (const file of files) {
    for (const m of fs.readFileSync(file, "utf-8").matchAll(/vite_script '([^']+)'/g)) {
      names.add(m[1]);
    }
  }
  return [...names].sort();
}

function resolveFile(base: string): string | null {
  for (const candidate of [base, `${base}.ts`, `${base}.tsx`, `${base}/index.ts`]) {
    if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) return candidate;
  }
  return null;
}

/** Static (non-type) import/export-from specifiers of a TS source. */
function staticSpecifiers(source: string): string[] {
  const out: string[] = [];
  const pattern =
    /^\s*(?:import|export)\s+(?!type\b)(?:[\s\S]*?\sfrom\s+)?["']([^"']+)["']/gm;
  for (const m of source.matchAll(pattern)) out.push(m[1]);
  return out;
}

/** Return the import chain from `entry` to a Monaco module, or null. */
function chainToMonaco(entry: string): string[] | null {
  const seen = new Set<string>();
  const walk = (file: string, chain: string[]): string[] | null => {
    if (seen.has(file)) return null;
    seen.add(file);
    for (const spec of staticSpecifiers(fs.readFileSync(file, "utf-8"))) {
      const here = [...chain, spec];
      if (MONACO.test(spec)) return here;
      let target: string | null = null;
      if (spec.startsWith(".")) target = resolveFile(path.resolve(path.dirname(file), spec));
      else if (spec.startsWith("@/")) target = resolveFile(path.join(SHARED, spec.slice(2)));
      else if (spec.startsWith("@utils/"))
        target = resolveFile(path.join(SHARED, "utils", spec.slice(7)));
      if (target && /\.tsx?$/.test(target)) {
        const found = walk(target, here);
        if (found) return found;
      }
    }
    return null;
  };
  return walk(entry, [path.relative(ROOT, entry)]);
}

describe("global (every-page) vite entries", () => {
  const entries = getEntryPoints(ROOT);
  const names = globalEntryNames();

  it("includes the workspace viewer that used to drag Monaco in", () => {
    expect(names).toContain("shared/workspace-viewer-init");
  });

  it("never statically import the Monaco editor", () => {
    const offenders = names
      .filter((name) => entries[name])
      .map((name) => ({ name, chain: chainToMonaco(entries[name]) }))
      .filter((r) => r.chain !== null);
    expect(offenders).toEqual([]);
  });
});
