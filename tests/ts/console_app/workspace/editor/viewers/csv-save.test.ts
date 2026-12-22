/** The console's table editor saves the file, or offers no saving at all. */
import { describe, expect, it } from "vitest";
import { DataTableManager } from "@/components/data-table/DataTableManager";
import { fileUrl } from "@console_app/_workspace/editor/viewers/file-url";
import { asFile, savesUnchanged } from "@console_app/_workspace/editor/viewers/csv-file";

function load(text: string, path: string): DataTableManager {
  document.body.innerHTML = '<div id="t"></div>';
  const table = new DataTableManager({ container: "#t", readOnly: true });
  table.loadFromCSVContent(text, path);
  return table;
}

const LONG = `id,day\n${Array.from({ length: 2500 }, (_, i) => `${i},2026-01-01`).join("\n")}\n`;

describe("a table saved from the console", () => {
  it.each([
    ["headers, dates and quotes", 'day,"Dose, mg"\n2026-01-01,"say ""a"""\n', "a.csv"],
    ["tab separated", "a\tb, c\n1\t2\n", "a.tsv"],
    ["Windows line ends", "a,b\r\n1,2\r\n", "a.csv"],
    ["no last newline", "a,b\n1,2", "a.csv"],
    ["more than 1,000 rows", LONG, "a.csv"],
  ])("gives back the same file: %s", (_name, text, path) => {
    const table = load(text, path);
    expect(asFile(table, text, path)).toBe(text);
  });

  it.each([
    ["two columns of one name", "a,a\n1,2\n"],
    ["quotes nobody needs", '"a","b"\n"1","2"\n'],
    ["spaces around a value", "a,b\n 1 ,2\n"],
  ])("is not offered when saving would change more: %s", (_name, text) => {
    const table = load(text, "a.csv");
    expect(savesUnchanged(table, text, "a.csv")).toBe(false);
  });
});

describe("the address of a file", () => {
  it("keeps folders and allows any character in a name", () => {
    expect(fileUrl("data/a #1?.csv", "7", { raw: "true" })).toBe(
      "/api/workspace/file-content/data/a%20%231%3F.csv?project_id=7&raw=true",
    );
  });
});
