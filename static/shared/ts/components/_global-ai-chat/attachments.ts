/**
 * Files attached to the next message, shown as chips (「添付: data.csv」) above
 * the message box. The saved path goes to the model only, inside that turn's
 * prompt; the user's bubble and the saved history show the file name.
 */

let pending: string[] = [];
interface Upload {
  names: string[];
  order: number;
  failed: boolean;
}

const uploads = new Set<Upload>();
// Names can repeat and completion order can change. Keep paths out of the DOM.
const removalTargets = new WeakMap<Element, Upload | string>();
let uploadOrder = 0;

export function hasUnresolvedUploads(): boolean {
  return uploads.size > 0;
}

/** Each upload belongs to one draft. Removed or cleared uploads cannot reattach. */
export function beginUpload(input: HTMLElement, names: string[]) {
  const upload = { names, order: ++uploadOrder, failed: false };
  uploads.add(upload);
  renderAttachmentChips(input);
  return (paths: string[], target: HTMLElement = input): string[] => {
    if (!uploads.has(upload)) return [];
    if (!paths.length || paths.length !== names.length ||
        paths.some((path) => typeof path !== "string" || !path.trim())) {
      upload.failed = true;
      renderAttachmentChips(target);
      return [];
    }
    uploads.delete(upload);
    const active = target.ownerDocument.activeElement;
    if (active && removalTargets.get(active) === upload) {
      removalTargets.set(active, paths[0]);
    }
    addAttachments(paths, target);
    return paths;
  };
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
  const active = doc.activeElement;
  // An embedded document can still report a focused button while the user
  // types in the parent page. Never move focus back from another document.
  const focused = active && host.contains(active) && doc.hasFocus()
    ? removalTargets.get(active)
    : undefined;

  function refreshAfterRemoval(event: MouseEvent): void {
    // Preserve keyboard position across replaceChildren. A pointer tap
    // should not open the on-screen keyboard after the last removal.
    const index = event.detail === 0 && event.currentTarget === doc.activeElement
      ? Array.from(host.querySelectorAll("button")).indexOf(doc.activeElement as HTMLButtonElement)
      : -1;
    renderAttachmentChips(input);
    if (index < 0) return;
    const buttons = host.querySelectorAll("button");
    (buttons[Math.min(index, buttons.length - 1)] ?? input).focus();
  }

  host.replaceChildren(
    ...pending.map((path) => {
      const chip = doc.createElement("span");
      chip.className = "stx-shell-ai-attach-chip";
      chip.title = fileName(path);
      const text = doc.createElement("span");
      text.textContent = `${attachedLabel(doc)}: ${chip.title}`;
      chip.append(text);
      const remove = doc.createElement("button");
      removalTargets.set(remove, path);
      remove.type = "button";
      remove.className = "stx-shell-ai-attach-remove";
      remove.setAttribute("aria-label", doc.documentElement.lang.startsWith("ja")
        ? `${chip.title} の添付を解除` : `Remove attachment ${chip.title}`);
      remove.textContent = "×";
      remove.addEventListener("click", (event) => {
        pending = pending.filter((p) => p !== path);
        refreshAfterRemoval(event);
      });
      chip.appendChild(remove);
      return chip;
    }),
  );
  const ja = doc.documentElement.lang.startsWith("ja");
  for (const upload of uploads) {
    const chip = doc.createElement("span");
    chip.className = "stx-shell-ai-attach-chip";
    chip.setAttribute("role", upload.failed ? "alert" : "status");
    const label = upload.failed
      ? (ja ? "添付失敗・×で解除" : "Upload failed, remove to continue")
      : (ja ? "添付中です。完了後に送信してください" : "Uploading, wait to send");
    const text = doc.createElement("span");
    // Keep selection order stable even when another upload finishes first.
    const n = upload.names.length;
    const count = n > 1 ? (ja ? `${n}件 ` : `${n} files `) : "";
    const names = upload.names.join(ja ? "、" : ", ");
    const item = `#${upload.order} ${count}${names}`;
    chip.title = item;
    text.textContent = `#${upload.order} ${count}${label} · ${names}`;
    chip.append(text);
    const remove = doc.createElement("button");
    removalTargets.set(remove, upload);
    remove.type = "button";
    remove.className = "stx-shell-ai-attach-remove";
    remove.setAttribute("aria-label", ja ? `${item} の添付を解除` : `Remove attachment ${item}`);
    remove.textContent = "×";
    remove.addEventListener("click", (event) => {
      uploads.delete(upload);
      refreshAfterRemoval(event);
    });
    chip.append(remove);
    host.append(chip);
  }
  host.hidden = pending.length === 0 && !hasUnresolvedUploads();
  if (focused !== undefined) {
    const buttons = Array.from(host.querySelectorAll("button"));
    buttons.find((button) => removalTargets.get(button) === focused)?.focus();
  }
  return host;
}

/** Add saved paths to the next message and show them as chips. */
export function addAttachments(paths: string[], input: HTMLElement): void {
  for (const path of paths) if (!pending.includes(path)) pending.push(path);
  renderAttachmentChips(input);
}

/** Forget the pending files (after the message carrying them was sent). */
export function clearAttachments(doc: Document = document): void {
  uploads.clear();
  uploadOrder = 0;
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
