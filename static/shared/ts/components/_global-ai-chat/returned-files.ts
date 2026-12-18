/**
 * The files a step returned (a PDF, a CSV), linked under the answer when the
 * answer's own text does not link them: the model may name 「記事の PDF」 in
 * words without the address. Named by file, opened outside the panel.
 */

import { isFileLink, linkLabel } from "./markdown-render";
import { appendOpenLink } from "./message-actions";

export const MAX_RETURNED_FILES = 5;

export function appendReturnedFiles(msgEl: HTMLElement, returned: Set<string>): number {
  const answer = [...msgEl.querySelectorAll<HTMLAnchorElement>(".ai-md-segment a[href]")].map(
    (a) => a.getAttribute("href"),
  );
  let added = 0;
  for (const url of returned) {
    if (added >= MAX_RETURNED_FILES) break;
    if (!isFileLink(url) || answer.includes(url)) continue;
    appendOpenLink(msgEl, url, linkLabel(url));
    added += 1;
  }
  return added;
}
