/**
 * Bash execution helper for the AI chat "!" prefix mode.
 */

import { API_URLS } from "../../utils/api-urls";

export interface BashResult {
  text: string;
  returncode: number | undefined;
}

export async function execBashCommand(
  command: string,
  projectSlug: string | null,
  csrfToken: string,
): Promise<BashResult> {
  const resp = await fetch(API_URLS.llm.bash, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrfToken,
    },
    body: JSON.stringify({ command, project_slug: projectSlug }),
  });

  const d = (await resp.json()) as {
    stdout?: string;
    stderr?: string;
    returncode?: number;
    error?: string;
  };

  const text = d.error
    ? `Error: ${d.error}`
    : `${d.stdout ?? ""}${d.stderr ? `\nstderr: ${d.stderr}` : ""}`.trim() ||
      "(no output)";

  return { text, returncode: d.returncode };
}

/**
 * Run *command* for the pane and write the outcome into a new message made by
 * *createMsgEl* (output as preformatted text, or the error). Returns the text
 * shown, or ``null`` on error.
 */
export async function runBashInto(
  command: string,
  projectSlug: string | null,
  csrfToken: string,
  createMsgEl: (role: "assistant" | "error") => HTMLElement,
): Promise<string | null> {
  try {
    const { text } = await execBashCommand(command, projectSlug, csrfToken);
    const outEl = createMsgEl("assistant");
    const pre = document.createElement("pre");
    pre.style.cssText = "margin:0;white-space:pre-wrap;font-family:monospace";
    pre.textContent = text;
    outEl.replaceChildren(pre);
    return text;
  } catch (err) {
    createMsgEl("error").textContent = `Bash error: ${err}`;
    return null;
  }
}
