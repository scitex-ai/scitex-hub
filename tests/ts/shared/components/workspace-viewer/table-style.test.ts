/** A table in the viewer has lines and readable headings in both themes. */
import { readFileSync } from "node:fs";

import { expect, it } from "vitest";

const read = (path: string) => readFileSync(path, "utf-8");

it("the shell loads the table's styles", () => {
  // Arrange
  const shell = read("static/shared/ts/shell-css-imports.ts");
  // Act
  const loaded = shell.includes('import "/static/shared/css/components/data-table/base.css"');
  // Assert
  expect(loaded).toBe(true);
});

it("a color the console alone defines falls back to the theme's", () => {
  // Arrange
  const css = read("static/shared/css/components/data-table/base.css");
  // Act
  const bare = [...css.matchAll(/var\(--vis-[a-z-]+,(?!\s*var\(--workspace-)[^)]*\)/g)];
  // Assert
  expect(bare).toEqual([]);
});
