/** A saved chat message, rendered into its bubble as it was first shown. */

import { readActiveProjectSlug } from "./context";
import { renderMedia } from "./media-renderer";
import {
  fixExternalLinks,
  highlightCodeBlocks,
  renderMarkdown,
} from "./markdown-render";
import { appendSavedToolTags, type ToolStep } from "./tool-tags";

export type StoredRole = "user" | "assistant" | "error" | "note";
export type StoredMedia = Array<{ type: string; path: string; ext: string }>;

export function fillStoredMessage(
  el: HTMLElement,
  role: StoredRole,
  text: string,
  tools?: Array<string | ToolStep>,
  media?: StoredMedia,
): HTMLElement {
  if (role === "assistant" && text) {
    const wrapper = document.createElement("div");
    wrapper.className = "ai-md-segment";
    wrapper.innerHTML = renderMarkdown(text);
    highlightCodeBlocks(wrapper);
    fixExternalLinks(wrapper);
    el.appendChild(wrapper);
  } else {
    el.appendChild(document.createTextNode(text));
  }
  // A saved model/project change line: the same neutral status line.
  if (role === "note") el.setAttribute("role", "status");
  if (tools?.length) appendSavedToolTags(el, tools);
  const slug = readActiveProjectSlug() || "";
  const user =
    document.querySelector<HTMLElement>("[data-project-owner]")?.dataset
      .projectOwner || "";
  if (media?.length && user && slug)
    for (const ref of media) el.appendChild(renderMedia(ref, user, slug));
  return el;
}
