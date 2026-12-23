/** Shrink an image in the browser until its file is small enough to send. */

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

/** The bytes of *blob* in base64, without the ``data:`` prefix. */
export function toBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve((reader.result as string).split(",")[1] ?? "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}
