/** When a table may be saved over its file, and what is written. */

interface Exporter {
  exportToCSV(delimiter?: string): string;
}

/** The table as the file's text: its delimiter, line ends and last newline. */
export function asFile(
  table: Exporter,
  original: string,
  filePath: string,
): string {
  const text = table.exportToCSV(filePath.toLowerCase().endsWith(".tsv") ? "\t" : ",");
  const end = /(\r?\n)*$/.exec(original)![0];
  return (original.includes("\r\n") ? text.replace(/\n/g, "\r\n") : text) + end;
}

/** Saving is offered only when the untouched table gives back the very file. */
export function savesUnchanged(
  table: Exporter,
  original: string,
  filePath: string,
): boolean {
  return asFile(table, original, filePath) === original;
}
