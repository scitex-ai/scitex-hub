/** Image, webcam and sketch input of the chat composer, wired to its buttons. */

import { ImageInputManager } from "./image-input";
import { SketchCanvas } from "./sketch-canvas";
import { WebcamCapture } from "./webcam-capture";

export interface ImageCaptureRefs {
  inputEl: HTMLTextAreaElement | null;
  imagePreviewEl: HTMLElement | null;
  imageFileInput: HTMLInputElement | null;
  cameraBtn: HTMLButtonElement | null;
  sketchBtn: HTMLButtonElement | null;
}

/** The composer's image input, or null when the page has no preview area. */
export function initImageCapture(refs: ImageCaptureRefs): ImageInputManager | null {
  if (!refs.imagePreviewEl || !refs.imageFileInput) return null;
  const imageInput = new ImageInputManager(refs.imagePreviewEl, refs.imageFileInput);
  const welcomeEl = document.getElementById("chat-welcome-input");
  for (const input of [refs.inputEl, welcomeEl]) {
    if (input instanceof HTMLTextAreaElement) imageInput.bindPaste(input);
  }
  const sketch = new SketchCanvas(imageInput);
  const webcam = new WebcamCapture(imageInput, refs.imageFileInput);
  refs.cameraBtn?.addEventListener("click", () => void webcam.open());
  refs.sketchBtn?.addEventListener("click", () => sketch.open());
  return imageInput;
}
