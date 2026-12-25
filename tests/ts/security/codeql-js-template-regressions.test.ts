import { describe, expect, it } from "vitest";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const source = (path: string) =>
  readFileSync(resolve(process.cwd(), path), "utf8");

describe("CodeQL JavaScript and template regressions", () => {
  it("builds writer section dropdowns as DOM instead of HTML strings", () => {
    const controller = source(
      "apps/workspace/writer_app/static/writer_app/ts/utils/_section-dropdown/SectionDropdown.ts",
    );
    const renderer = source(
      "apps/workspace/writer_app/static/writer_app/ts/utils/_section-dropdown/rendering.ts",
    );
    expect(controller).not.toMatch(/dropdownContainer\.innerHTML\s*=/);
    expect(renderer).not.toMatch(/\.innerHTML\s*=/);
    expect(renderer).toContain("textContent");
  });

  it("uses DOM builders and safe project URLs for AI rich media", () => {
    const media = source(
      "static/shared/ts/components/_global-ai-chat/media-renderer.ts",
    );
    expect(media).not.toMatch(/\.innerHTML\s*=/);
    expect(media).toContain("encodeURIComponent");
    // SVG MIME, inert image DOM and object-URL cleanup are exercised by
    // svg-media-blob-behavior.test.ts using the real renderer and Blob.
  });

  it("validates sidebar fallback navigation before assigning it", () => {
    const sidebar = source("static/shared/ts/components/sidebar/index.ts");
    expect(sidebar).toContain("safeSameOriginNavigationUrl");
    expect(sidebar).not.toMatch(/location\.href\s*=\s*href/);
  });

  it("constructs workspace viewer errors as text without logging paths", () => {
    const viewer = source(
      "static/shared/ts/components/workspace-viewer/index.ts",
    );
    expect(viewer).toContain('"[WorkspaceViewer] Failed to load a file"');
    expect(viewer).not.toMatch(/mediaContainer\.innerHTML\s*=/);
    expect(viewer).toContain("createViewerPlaceholder");
  });

  it("runs no outside script on every page, and pins the one of the PDF page", () => {
    const outside = (path: string) =>
      [...source(path).matchAll(/<script\s+[^>]*src=["']https:\/\/[^"']+["'][^>]*>/g)].map((m) => m[0]);
    expect(outside("templates/global_base_partials/global_body_scripts.html")).toEqual([]);
    const debug = outside("apps/workspace/writer_app/templates/writer_app/pdf_debug.html");
    expect(debug).toHaveLength(1);
    expect(debug[0]).toContain(
      'integrity="sha384-/1qUCSGwTur9vjf/z9lmu/eCUYbpOTgSjmpbMQZ1/CtX2v/WcAIKqRv+U1DUCG6e"',
    );
    expect(debug[0]).toContain('crossorigin="anonymous"');
  });

  it.each([
    ["marked-11.1.1.min.js", "zbcZAIxlvJtNE3Dp5nxLXdXtXyxwOdnILY1TDPVmKFhl4r4nSUG1r8bcFXGVa4Te"],
    ["purify-3.5.0.min.js", "DOUwTXbuiiQxlONuue5N42674XXDfjIJ/LTPtJMZ2ZV1Ir4NRQ3OnM/yM505YQAc"],
    ["highlight-11.9.0.min.js", "F/bZzf7p3Joyp5psL90p/p89AZJsndkSoGwRpXcZhleCWhd8SnRuoYo4d0yirjJp"],
    ["highlightjs-line-numbers-2.8.0.min.js", "+ch8x/dgaV//v6Sa8m4v5+7KScnpCuxHqilN8njQ013CEKg3Fbd8Q3oN9tfpouLh"],
  ])("serves %s unchanged from its release", (file, sha384) => {
    const bytes = readFileSync(resolve(process.cwd(), "static/vendor/markdown", file));
    expect(createHash("sha384").update(bytes).digest("base64")).toBe(sha384);
  });
});
