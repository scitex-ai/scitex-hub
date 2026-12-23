/** Why the server refused, in its own words; the status when it gave none. */
export async function refusalReason(response: Response): Promise<string> {
  const status = `HTTP ${response.status}`;
  try {
    const answer: unknown = JSON.parse(await response.text());
    if (typeof answer !== "object" || answer === null) return status;
    const { error, message } = answer as Record<string, unknown>;
    const said = [error, message].find((t) => typeof t === "string" && t.trim());
    return typeof said === "string" ? said.trim() : status;
  } catch {
    return status;
  }
}
