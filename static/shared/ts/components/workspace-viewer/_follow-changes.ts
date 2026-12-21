/**
 * The viewer follows live changes to the project's files.
 *
 * The files tree passes each batch of live changes on as FILES_CHANGED_EVENT
 * (repo-monitor/types.ts). A file the AI, or anyone, deleted or moved away
 * closes, and a file someone edited reloads, so the reader never looks at a
 * stale copy (operator, 2026-12-21: when the AI does something, the page
 * should show it).
 */

import type { FsEvent } from "../repo-monitor/types";

export type FileChange = Pick<FsEvent, "event" | "path">;

/** What the shown file needs after ``changes``: close it, reload it, or nothing. */
export function shownFileAction(
  shown: string,
  changes: readonly FileChange[],
): "close" | "reload" | null {
  if (!shown) return null;
  const last = changes
    .filter((c) => c.path === shown || shown.startsWith(`${c.path}/`))
    .pop();
  if (!last) return null;
  // A Hub move arrives as delete + create; the watcher's own "move" names
  // the path the file left.
  return last.event === "delete" || last.event === "move" ? "close" : "reload";
}

/** The file the viewer shows: its data-ai-viewer-active hint, minus the type. */
export function shownFile(sidebar: HTMLElement | null): string {
  return sidebar?.dataset.aiViewerActive?.split(" (")[0] ?? "";
}
