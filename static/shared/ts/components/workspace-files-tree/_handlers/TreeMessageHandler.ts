/**
 * TreeMessageHandler - what the file tree tells the person
 *
 * One notice at a time, below the site header: "Uploading 3 files..." gives way
 * to "Added 3 files". It used to be sent to a function no page defines, so an
 * upload that worked and one that failed looked the same: nothing.
 */

import { headerBottomPx } from "../../../utils/ui";

const NOTICE = "wft-notice";
/** 0: stays until it is clicked. */
const SHOWN_MS = { success: 5000, info: 20000, error: 0 };

export function showTreeMessage(
  message: string,
  type: "success" | "error" | "info",
): void {
  document.querySelector(`.${NOTICE}`)?.remove();
  const notice = document.createElement("div");
  notice.className = `${NOTICE} ${NOTICE}--${type}`;
  notice.setAttribute("role", type === "error" ? "alert" : "status");
  notice.style.top = `${headerBottomPx()}px`;
  notice.textContent = message;
  notice.addEventListener("click", () => notice.remove());
  document.body.append(notice);
  const stays = SHOWN_MS[type];
  if (stays) window.setTimeout(() => notice.remove(), stays);

  console[type === "error" ? "error" : "info"](
    `[WorkspaceFilesTree] ${message}`,
  );
}
