/**
 * What can be done with a file that is no text: download it, or put another one
 * in its place. Said above the picture or the PDF, instead of an "Editor" that
 * takes no key.
 */

import { getCsrfToken } from "../../utils/csrf";
import { word } from "../../utils/page-words";
import { chooseFiles } from "../workspace-files-tree/_handlers/ChosenFiles";
import { showTreeMessage } from "../workspace-files-tree/_handlers/TreeMessageHandler";

export interface BinaryFile {
  path: string;
  owner: string;
  slug: string;
  downloadUrl: string;
  canEdit: boolean;
  /** Draw the file again. */
  replaced: () => void;
}

function ending(name: string): string {
  return name.includes(".") ? name.split(".").pop()!.toLowerCase() : "";
}

/** Put *file* in the place of the target. The sentence to show, or "". */
export async function replaceFile(
  target: BinaryFile,
  file: File,
  send: typeof fetch = (url, init) => fetch(url, init),
): Promise<string> {
  if (ending(file.name) !== ending(target.path)) {
    return `${word("Choose a file of the same kind:")} .${ending(target.path)}`;
  }
  const form = new FormData();
  form.append("file", file);
  form.append("path", target.path);
  form.append("on_conflict", "replace");
  const failed = word("The file could not be replaced. Please try again.");
  try {
    const response = await send(
      `/${target.owner}/${target.slug}/api/files/upload/`,
      { method: "POST", headers: { "X-CSRFToken": getCsrfToken() }, body: form },
    );
    const answer = await response.json();
    return answer.success ? "" : answer.message || answer.error || failed;
  } catch (error) {
    console.error("[WorkspaceViewer] Replacing failed", error);
    return failed;
  }
}

/** For a Word file: what Writer does with it, and the way there. */
function wordNote(target: BinaryFile): HTMLElement[] {
  const here = document.querySelector<HTMLElement>("[data-write-here]");
  const button = here?.querySelector<HTMLAnchorElement>("[data-write-a-paper]");
  if (!here || !button || !["doc", "docx"].includes(ending(target.path))) return [];
  const note = document.createElement("span");
  note.className = "ws-viewer-binary__text";
  note.textContent = here.dataset.wordNote ?? "";
  const link = document.createElement("a");
  link.className = "ws-viewer-binary__action";
  link.href = button.href;
  link.textContent = button.textContent?.trim() ?? "";
  return [note, link];
}

export function binaryBar(target: BinaryFile): HTMLElement {
  const bar = document.createElement("div");
  bar.className = "ws-viewer-binary";
  const text = document.createElement("span");
  text.className = "ws-viewer-binary__text";
  text.textContent = target.canEdit
    ? word("This kind of file cannot be edited here. Download it, or replace it.")
    : word("This kind of file cannot be edited here. You can download it.");
  const download = document.createElement("a");
  download.className = "ws-viewer-binary__action";
  download.href = target.downloadUrl;
  download.download = target.path.split("/").pop() ?? "";
  download.textContent = word("Download");
  bar.append(text, ...wordNote(target), download);
  if (!target.canEdit) return bar;

  const replace = document.createElement("button");
  replace.type = "button";
  replace.className = "ws-viewer-binary__action";
  replace.textContent = word("Replace");
  replace.addEventListener("click", async () => {
    const [file] = await chooseFiles();
    if (!file) return;
    replace.disabled = true;
    const wrong = await replaceFile(target, file);
    replace.disabled = false;
    showTreeMessage(
      wrong || `${word("Replaced")}: ${target.path}`,
      wrong ? "error" : "success",
    );
    if (!wrong) target.replaced();
  });
  bar.append(replace);
  return bar;
}
