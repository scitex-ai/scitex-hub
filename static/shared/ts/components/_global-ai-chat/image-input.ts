/**
 * Image Input Manager for AI Chat
 *
 * Manages image attachments: file picker, clipboard paste, thumbnails, in the
 * message box the user sees. When the message is sent the images are shrunk to
 * the room the request has left (image-fit.ts).
 *
 * The limits and the messages come from the page: `[data-ai-image-limits]` in
 * assistant_status.html, from the server's own limits (llm_app/chat_limits.py).
 */

import { visibleComposer } from "./composer-keys";
import { fitImage, toBase64 } from "./image-fit";

interface Attachment {
  file: File;
  url: string;
  thumbEl: HTMLElement;
}

export interface ImagePayload {
  mime: string;
  base64: string;
}

/** Room one image takes in the request besides its own characters. */
const ENVELOPE_BYTES = 256;
/** Shrunk below this, a picture of a screen can no longer be read. */
const MIN_IMAGE_BYTES = 16 * 1024;
const NOTE_CLASS = "stx-shell-ai-image-note";

/** The server's limits and the translated messages, as the page states them. */
function limits(): DOMStringMap {
  const el = document.querySelector<HTMLElement>("[data-ai-image-limits]");
  if (!el) throw new Error("the page does not state the chat's image limits");
  return el.dataset;
}

export class ImageInputManager {
  private previewEl: HTMLElement;
  private fileInput: HTMLInputElement;
  private attachments: Attachment[] = [];

  constructor(previewEl: HTMLElement, fileInput: HTMLInputElement) {
    this.previewEl = previewEl;
    this.fileInput = fileInput;
    this.fileInput.addEventListener("change", () => this.onFilesSelected());
  }

  /** Bind clipboard paste on a textarea */
  bindPaste(textarea: HTMLTextAreaElement): void {
    textarea.addEventListener("paste", (e: ClipboardEvent) => {
      const files = Array.from(e.clipboardData?.items ?? [])
        .filter((item) => item.type.startsWith("image/"))
        .map((item) => item.getAsFile())
        .filter((file) => file !== null);
      if (files.length === 0) return;
      e.preventDefault();
      this.addFiles(files);
    });
  }

  /** Add image from a data URL (used by sketch canvas) */
  addImageFromDataUrl(dataUrl: string, mime: string): void {
    const byteStr = atob(dataUrl.split(",")[1]);
    const bytes = Uint8Array.from(byteStr, (char) => char.charCodeAt(0));
    this.addFiles([new File([bytes], "sketch.png", { type: mime })]);
  }

  hasAttachments(): boolean {
    return this.attachments.length > 0;
  }

  /**
   * The images, shrunk so that a request of *usedBytes* without them stays
   * inside the server's limit; null when they do not fit or cannot be read
   * (the pane then says so, and the draft stays).
   */
  async fitInto(usedBytes: number): Promise<ImagePayload[] | null> {
    const count = this.attachments.length;
    const room = Number(limits().requestBytes) - usedBytes - count * ENVELOPE_BYTES;
    const budget = Math.floor(((room / count) * 3) / 4); // base64: 4 characters for 3 bytes
    const files = this.attachments.map((a) => a.file);
    if (budget < MIN_IMAGE_BYTES && files.some((file) => file.size > budget)) {
      this.say("textNoRoom");
      return null;
    }
    try {
      const payload: ImagePayload[] = [];
      for (const file of files) {
        const blob = await fitImage(file, budget);
        if (!blob) {
          this.say("textNoRoom");
          return null;
        }
        payload.push({ mime: blob.type, base64: await toBase64(blob) });
      }
      return payload;
    } catch (error) {
      console.error("[AI Chat] image:", error);
      this.say("textUnreadable");
      return null;
    }
  }

  clearAttachments(): void {
    for (const a of this.attachments) URL.revokeObjectURL(a.url);
    this.attachments = [];
    this.previewEl.innerHTML = "";
  }

  /** Render small inline thumbnails inside a user message bubble */
  renderInlineThumbsInto(container: HTMLElement): void {
    if (this.attachments.length === 0) return;
    const strip = document.createElement("div");
    strip.className = "stx-shell-ai-msg-thumbs";
    for (const a of this.attachments) {
      const img = document.createElement("img");
      // Its own address: the draft's is given back when the draft is cleared.
      img.src = URL.createObjectURL(a.file);
      img.className = "stx-shell-ai-msg-thumb";
      strip.appendChild(img);
    }
    container.appendChild(strip);
  }

  /* ── Private ────────────────────────────────────────────────── */

  private onFilesSelected(): void {
    const files = Array.from(this.fileInput.files ?? []);
    this.fileInput.value = "";
    if (files.length > 0) this.addFiles(files);
  }

  /** Attach all of *files*, or none and say why. */
  private addFiles(files: File[]): void {
    const { images, imageMb } = limits();
    if (files.some((file) => !file.type.startsWith("image/"))) {
      this.say("textUnreadable");
    } else if (this.attachments.length + files.length > Number(images)) {
      this.say("textTooMany");
    } else if (files.some((file) => file.size > Number(imageMb) * 1024 * 1024)) {
      this.say("textTooBig");
    } else {
      this.unsay();
      for (const file of files) this.addAttachment(file);
      this.place();
    }
  }

  private addAttachment(file: File): void {
    const url = URL.createObjectURL(file);
    const thumb = document.createElement("div");
    thumb.className = "stx-shell-ai-image-thumb";

    const img = document.createElement("img");
    img.src = url;
    thumb.appendChild(img);

    const removeBtn = document.createElement("button");
    removeBtn.className = "stx-shell-ai-image-thumb-remove";
    removeBtn.innerHTML = "&times;";
    removeBtn.addEventListener("click", () => this.removeAttachment(att));
    thumb.appendChild(removeBtn);

    this.previewEl.appendChild(thumb);
    const att: Attachment = { file, url, thumbEl: thumb };
    this.attachments.push(att);
  }

  private removeAttachment(att: Attachment): void {
    const idx = this.attachments.indexOf(att);
    if (idx >= 0) this.attachments.splice(idx, 1);
    URL.revokeObjectURL(att.url);
    att.thumbEl.remove();
    this.unsay();
  }

  /** Show the images above the message box the user sees. */
  private place(): void {
    const box = visibleComposer();
    const above = box?.closest(".stx-shell-ai-input-wrap") ?? box;
    if (above && above.previousElementSibling !== this.previewEl) {
      above.before(this.previewEl);
    }
  }

  private say(message: "textNoRoom" | "textUnreadable" | "textTooMany" | "textTooBig"): void {
    this.unsay();
    const note = document.createElement("p");
    note.className = NOTE_CLASS;
    note.setAttribute("role", "alert");
    note.textContent = limits()[message] ?? "";
    this.previewEl.appendChild(note);
    this.place();
  }

  private unsay(): void {
    this.previewEl.querySelector(`.${NOTE_CLASS}`)?.remove();
  }
}
