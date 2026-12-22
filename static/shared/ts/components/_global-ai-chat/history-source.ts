/**
 * The original text of a message, beside the bubble that shows it.
 *
 * An answer's bubble holds rendered markdown and step tags, so its visible
 * text is not what the AI wrote. To an AI that records its use the
 * conversation is sent in the original words: the server then recognises each
 * message as one already on record and stores no second copy of it.
 */

const sources = new WeakMap<HTMLElement, string>();

/** Remember the original *text* of the message shown in *el*. */
export function keepSource(el: HTMLElement, text: string): void {
  if (text) sources.set(el, text);
}

/** The original text of the message in *el*, when it is known. */
export function sourceText(el: HTMLElement): string | undefined {
  return sources.get(el);
}
