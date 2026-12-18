/**
 * Files attached to the next message, shown as chips (「添付: data.csv」) above
 * the message box. The saved path goes to the model only, inside that turn's
 * prompt; the user's bubble and the saved history show the file name.
 */

let pending: string[] = [];
let generation = 0;

/** Uploads may finish after the draft was sent or the conversation changed. */
export function attachmentGeneration(): number {
  return generation;
}

const CHIPS_CLASS = "stx-shell-ai-attachments";

/** The file name of a saved path. */
export function fileName(path: string): string {
  return path.split("/").filter(Boolean).pop() ?? path;
}

/** The page's translated chip label ("Attached" / 「添付」). */
export function attachedLabel(doc: Document = document): string {
  return doc.querySelector("[data-ai-attached-label]")?.textContent?.trim() || "Attached";
}

/** The files waiting to go with the next message. */
export function pendingAttachments(): string[] {
  return [...pending];
}

function chipsHost(input: HTMLElement): HTMLElement {
  const parent = input.parentElement ?? input;
  let host = parent.querySelector<HTMLElement>(`.${CHIPS_CLASS}`);
  if (!host) {
    host = input.ownerDocument.createElement("div");
    host.className = CHIPS_CLASS;
    parent.insertBefore(host, input);
  }
  return host;
}

/** Draw the pending files as chips (with a remove button) above *input*. */
export function renderAttachmentChips(input: HTMLElement): HTMLElement {
  const doc = input.ownerDocument;
  const host = chipsHost(input);
  host.replaceChildren(
    ...pending.map((path) => {
      const chip = doc.createElement("span");
      chip.className = "stx-shell-ai-attach-chip";
      chip.title = fileName(path);
      chip.textContent = `${attachedLabel(doc)}: ${fileName(path)}`;
      const remove = doc.createElement("button");
      remove.type = "button";
      remove.className = "stx-shell-ai-attach-remove";
      remove.setAttribute("aria-label", "×");
      remove.textContent = "×";
      remove.addEventListener("click", () => {
        pending = pending.filter((p) => p !== path);
        renderAttachmentChips(input);
      });
      chip.appendChild(remove);
      return chip;
    }),
  );
  host.hidden = pending.length === 0;
  return host;
}

/** Add saved paths to the next message and show them as chips. */
export function addAttachments(paths: string[], input: HTMLElement): void {
  for (const path of paths) if (!pending.includes(path)) pending.push(path);
  renderAttachmentChips(input);
}

/** Forget the pending files (after the message carrying them was sent). */
export function clearAttachments(doc: Document = document): void {
  generation++;
  pending = [];
  doc.querySelectorAll<HTMLElement>(`.${CHIPS_CLASS}`).forEach((host) => {
    host.replaceChildren();
    host.hidden = true;
  });
}

/**
 * The message as shown (typed text plus 「添付: name」) and as the model reads
 * it (typed text plus the saved paths). Empty when there is nothing to send.
 */
export function composeMessage(
  typed: string,
  doc: Document = document,
): { prompt: string; modelPrompt: string } {
  if (!pending.length) return { prompt: typed, modelPrompt: typed };
  const shown = `${attachedLabel(doc)}: ${pending.map(fileName).join(", ")}`;
  const paths = pending.map((p) => `- ${p}`).join("\n");
  return {
    prompt: typed ? `${typed}\n${shown}` : shown,
    modelPrompt: `${typed}\n\nAttached files (saved in the user's workspace):\n${paths}`.trim(),
  };
}
