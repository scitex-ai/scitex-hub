/**
 * Which addresses from data (terminal output, chat, tool results, files) may
 * become a link, a navigation or an image. Web pages and addresses on this
 * site are opened; for any other kind these return null and the caller shows
 * the address as text.
 */
function schemeOf(value: unknown): string | null {
  if (typeof value !== "string" || value.trim() === "") return null;
  try {
    // The browser's own parser, so what is checked is what would be opened.
    return new URL(value, document.baseURI).protocol;
  } catch {
    return null;
  }
}

/** The address when it is http(s) or relative to this site, else null. */
export function safeLinkUrl(value: unknown): string | null {
  const scheme = schemeOf(value);
  return scheme === "http:" || scheme === "https:" ? (value as string) : null;
}

const INLINE_IMAGE = /^\s*data:image\/(?:png|jpe?g|gif|webp|bmp|avif)[;,]/i;

/** As safeLinkUrl, and also blob: and inline bitmap images. */
export function safeImageUrl(value: unknown): string | null {
  const link = safeLinkUrl(value);
  if (link !== null) return link;
  const scheme = schemeOf(value);
  if (scheme === "blob:") return value as string;
  return scheme === "data:" && INLINE_IMAGE.test(value as string)
    ? (value as string)
    : null;
}
