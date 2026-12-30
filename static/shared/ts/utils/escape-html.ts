/** Text that is put into HTML source: safe as element content and inside a quoted attribute. */
const ENTITIES: Record<string, string> = {
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
};

export function escapeHtml(text: unknown): string {
  return String(text ?? "").replace(/[&<>"']/g, (char) => ENTITIES[char]);
}

/** What an error says. Mermaid throws plain objects, which would read "[object Object]". */
export function errorText(error: unknown): string {
  const { message, str } = (error ?? {}) as { message?: unknown; str?: unknown };
  return [message, str].find((text) => typeof text === "string" && text !== "") as string ?? String(error);
}
