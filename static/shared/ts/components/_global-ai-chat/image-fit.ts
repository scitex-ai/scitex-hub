/** Images in the browser: a small preview, and a file small enough to send. */

const MAX_EDGE_PX = 1920;
const ATTEMPTS = 8;

/**
 * *file* itself when it is at most *budget* bytes, else a smaller JPEG of it;
 * null when it does not get that small. Throws when it cannot be read.
 */
export async function fitImage(file: Blob, budget: number): Promise<Blob | null> {
  if (file.size <= budget) return file;
  const bitmap = await createImageBitmap(file);
  try {
    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d")!;
    let scale = Math.min(1, MAX_EDGE_PX / Math.max(bitmap.width, bitmap.height));
    for (let attempt = 0; attempt < ATTEMPTS; attempt++) {
      canvas.width = Math.max(1, Math.round(bitmap.width * scale));
      canvas.height = Math.max(1, Math.round(bitmap.height * scale));
      // JPEG has no transparency: white, as on paper.
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise<Blob | null>((resolve) =>
        // First the same size with less quality, then fewer pixels.
        canvas.toBlob(resolve, "image/jpeg", attempt ? 0.78 : 0.9),
      );
      if (!blob) throw new Error("the browser made no image");
      if (blob.size <= budget) return blob;
      if (attempt) scale *= Math.min(0.9, Math.sqrt(budget / blob.size));
    }
    return null;
  } finally {
    bitmap.close();
  }
}

/** Pixels of a preview's edge; it is shown at most 72 px wide, also on fine screens. */
const PREVIEW_PX = 144;

/**
 * A square preview of *file*, drawn when it is decoded. A drawing has no address:
 * nothing of the file but its pixels gets into the page. *unreadable* is called
 * for a file that is no picture, whatever its name says.
 */
export function imagePreview(file: Blob, unreadable: () => void): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = PREVIEW_PX;
  void createImageBitmap(file)
    .then((bitmap) => {
      const edge = Math.min(bitmap.width, bitmap.height);
      const [x, y] = [(bitmap.width - edge) / 2, (bitmap.height - edge) / 2];
      canvas
        .getContext("2d")!
        .drawImage(bitmap, x, y, edge, edge, 0, 0, PREVIEW_PX, PREVIEW_PX);
      bitmap.close();
    })
    .catch((error) => {
      console.error("[AI Chat] image:", error);
      unreadable();
    });
  return canvas;
}

/** The bytes of *blob* in base64, without the ``data:`` prefix. */
export function toBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve((reader.result as string).split(",")[1] ?? "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}
