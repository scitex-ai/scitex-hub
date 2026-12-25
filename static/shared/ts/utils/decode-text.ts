/**
 * A file's bytes as text, in the encoding they are written in.
 *
 * Much Japanese public data is Shift_JIS (cp932). ``Response.text()`` reads
 * everything as UTF-8 and loses all Japanese in such a file. Every try here is
 * strict. EUC-JP comes before Shift_JIS, because Shift_JIS accepts most EUC-JP
 * text as half-width katakana. A few single accented letters (Latin-1) can also
 * pass as Japanese, so the result must look like Japanese. Kanji without any
 * kana that Shift_JIS reads as half-width katakana may be either: not guessed.
 */

export interface DecodedText {
  text: string;
  /** Null when no encoding fits: some characters are then shown as "\uFFFD". */
  encoding: "UTF-8" | "EUC-JP" | "Shift_JIS" | null;
}

/** Kana, or two full-width characters in a row. */
const JAPANESE = /[\u3041-\u30FA]|[\u3000-\u30FF\u4E00-\u9FFF\uFF01-\uFF60]{2}/;

const KANA = /[\u3041-\u30FA]/;
const HALF_WIDTH_ONLY = /^[\u0000-\u007F\uFF61-\uFF9F]*$/;

function strictly(bytes: ArrayBuffer | Uint8Array, label: string): string | null {
  try {
    return new TextDecoder(label, { fatal: true }).decode(bytes);
  } catch {
    return null;
  }
}

export function decodeText(bytes: ArrayBuffer | Uint8Array): DecodedText {
  const utf8 = strictly(bytes, "utf-8");
  if (utf8 !== null) return { text: utf8, encoding: "UTF-8" };
  const eucJp = strictly(bytes, "euc-jp");
  const shiftJis = strictly(bytes, "shift_jis");
  const either =
    eucJp !== null &&
    shiftJis !== null &&
    !KANA.test(eucJp) &&
    HALF_WIDTH_ONLY.test(shiftJis);
  if (!either) {
    if (eucJp !== null && JAPANESE.test(eucJp))
      return { text: eucJp, encoding: "EUC-JP" };
    if (shiftJis !== null && JAPANESE.test(shiftJis))
      return { text: shiftJis, encoding: "Shift_JIS" };
  }
  return { text: new TextDecoder("utf-8").decode(bytes), encoding: null };
}

/**
 * Say over the file which encoding it was read in, unless it is UTF-8.
 * ``host`` is the positioned box around the text; an older note is removed.
 */
export function noteEncoding(
  host: HTMLElement,
  encoding: DecodedText["encoding"],
): void {
  host.querySelector(":scope > .ws-viewer-encoding")?.remove();
  if (encoding === "UTF-8") return;
  const note = document.createElement("div");
  note.className = "ws-viewer-encoding";
  note.textContent =
    encoding ?? "Unknown encoding: some characters cannot be shown";
  note.style.cssText =
    "position:absolute; right:20px; bottom:8px; z-index:5; padding:2px 8px;" +
    "font-size:0.8em; border:1px solid currentColor; border-radius:4px;" +
    "background:var(--bg-primary, Canvas); color:var(--text-secondary, CanvasText);";
  if (getComputedStyle(host).position === "static") host.style.position = "relative";
  host.appendChild(note);
}
