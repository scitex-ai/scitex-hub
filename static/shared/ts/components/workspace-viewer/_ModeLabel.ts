/**
 * The words and pictures on the viewer's mode toggle.
 *
 * On the title ("Viewer" / "Editor") they say what is shown; where the file has
 * two sides they say what a tap switches to.
 */

import { word } from "../../utils/page-words";

export interface ModeLabel {
  icon: string;
  label: string;
  title: string;
}

const EYE = "fas fa-eye";
const PENCIL = "fas fa-pencil-alt";

/** A file with one side only. */
export function plainLabel(isEditor: boolean): ModeLabel {
  const label = word(isEditor ? "Editor" : "Viewer");
  return { icon: isEditor ? PENCIL : EYE, label, title: label };
}

/** A table or a diagram, shown as text (`isEdit`) or drawn. */
export function toggleLabel(isEdit: boolean): ModeLabel {
  return {
    ...plainLabel(!isEdit),
    title: word(isEdit ? "Switch to Viewer" : "Switch to Editor"),
  };
}

/**
 * Markdown: "Rendered" while the source is shown; else "Edit", or "Raw" for
 * somebody who may only read.
 */
export function markdownLabel(isSource: boolean, canEdit: boolean): ModeLabel {
  if (isSource) {
    const title = word("Show rendered markdown");
    return { icon: EYE, label: word("Rendered"), title };
  }
  if (canEdit) {
    const title = word("Edit this file");
    return { icon: PENCIL, label: word("Edit"), title };
  }
  const title = word("Show raw markdown");
  return { icon: "fas fa-code", label: word("Raw"), title };
}

function fill(element: HTMLElement, { icon, label, title }: ModeLabel): void {
  const picture = document.createElement("i");
  picture.className = icon;
  picture.setAttribute("aria-hidden", "true");
  element.replaceChildren(picture, ` ${label}`);
  element.title = title;
}

/** Put *shown* on the toggle, and on the title of the folded pane. */
export function showLabel(toggle: HTMLElement, shown: ModeLabel): void {
  if (toggle.classList.contains("ws-viewer-mode-toggle-title")) {
    fill(toggle, shown);
  } else {
    const icon = toggle.querySelector("i");
    if (icon) icon.className = shown.icon;
    toggle.title = shown.title;
  }
  const short = document.getElementById("ws-viewer-title-short");
  if (short) fill(short, shown);
}
