/**
 * A table cell keeps exactly what the file says.
 *
 * It becomes a number only when the number is written the same way again:
 * "2026-01-01", "3 mg", "007", "1.50" and "1e-5" stay text, so neither the
 * view nor a saved file changes them.
 */
export function cellValue(text: string): string | number {
  const value = Number(text);
  return text !== "" && Number.isFinite(value) && String(value) === text ? value : text;
}

/** A cell or a header as it is written into a CSV file. */
export function csvCell(value: unknown, delimiter = ","): string {
  const text = String(value);
  return /["\r\n]/.test(text) || text.includes(delimiter) ? `"${text.replace(/"/g, '""')}"` : text;
}
