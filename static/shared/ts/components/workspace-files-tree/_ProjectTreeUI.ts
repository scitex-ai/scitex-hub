/**
 * Workspace Files Tree - Project UI wiring
 *
 * The file tree is the default Project UI on every project entry point
 * (My Projects, Public Projects, /<owner>/<slug>/, /tree/ and /blob/ deep
 * links — operator 2026-09-14). The server renders the mount with:
 *
 *   data-read-only="true"  viewer cannot write  -> TreeConfig.readOnly
 *   data-focus-path="a/b"  /tree/<branch>/a/b    -> expand that folder
 *   data-open-file="a/b.py" /blob/a/b.py         -> open it in the viewer
 *
 * and, for an empty project, a sibling [data-tree-empty] block ("No files
 * yet", plus Upload / New file when the viewer can write).
 */

import type { WorkspaceFilesTree } from "./WorkspaceFilesTree";
import type { TreeMessages } from "./types";
import { FileUpload } from "./_handlers/FileUpload";
import { showTreeMessage } from "./_handlers/TreeMessageHandler";
import { getCsrfToken } from "../../utils/csrf";

export function isReadOnlyMount(pane: HTMLElement): boolean {
  return pane.dataset.readOnly === "true";
}

/** The tree's translated texts, from the mount's data-msg-* attributes. */
export function readTreeMessages(pane: HTMLElement): TreeMessages {
  const d = pane.dataset;
  const messages: TreeMessages = {
    confirmDeleteOne: d.msgConfirmDeleteOne,
    confirmDeleteMany: d.msgConfirmDeleteMany,
    confirmDeleteNote: d.msgConfirmDeleteNote,
    newFile: d.msgNewFile,
    newFolder: d.msgNewFolder,
    rename: d.msgRename,
    delete: d.msgDelete,
  };
  return Object.fromEntries(
    Object.entries(messages).filter(([, v]) => v),
  ) as TreeMessages;
}

/**
 * The pane header's New file / New folder buttons ([data-tree-header-action]):
 * create inside the selected folder (or the selected file's folder), else at
 * the project root, with the tree's inline name input.
 */
export function wireHeaderActions(
  root: ParentNode,
  getTree: () => WorkspaceFilesTree | undefined,
): void {
  root
    .querySelectorAll<HTMLElement>("[data-tree-header-action]")
    .forEach((btn) => {
      if (btn.dataset.wired) return;
      btn.dataset.wired = "1";
      btn.addEventListener("click", () => {
        const tree = getTree();
        const action = btn.dataset.treeHeaderAction;
        if (!tree || !action) return;
        const selected = tree.getSelectedPaths()[0] ?? "";
        void tree.runAction(action, selected);
      });
    });
}

/**
 * Start noting whether the reader opens a file. Call it before the tree is
 * built: the page's own file (a /blob/ link, or the README by default) opens
 * only once the tree has loaded, and it replaced a file the reader had
 * already tapped (iPhone report 2026-12-13).
 */
export function watchFileOpens(): () => boolean {
  let opened = false;
  document.addEventListener("file-open", () => (opened = true), { once: true });
  return () => opened;
}

/** Expand a /tree/ folder, or reveal and open a /blob/ file. */
export async function applyDeepLink(
  pane: HTMLElement,
  tree: WorkspaceFilesTree,
  readerOpenedAFile: () => boolean = () => false,
): Promise<void> {
  const folder = pane.dataset.focusPath;
  const file = pane.dataset.openFile;
  if (folder) await tree.focusDirectory(folder, false);
  if (!file || readerOpenedAFile()) return;
  await tree.expandPath(file);
  // Let every DOMContentLoaded handler finish first: the viewer registers
  // its file-open listener in its own handler (workspace-viewer/init.ts).
  window.setTimeout(() => {
    if (readerOpenedAFile()) return;
    document.dispatchEvent(
      new CustomEvent("file-open", { detail: { path: file } }),
    );
  }, 0);
}

/** Show/hide the empty state as the tree gains items; wire its buttons. */
export function wireEmptyState(
  pane: HTMLElement,
  tree: WorkspaceFilesTree,
  project: { ownerUsername: string; projectSlug: string },
): void {
  const empty =
    pane.parentElement?.querySelector<HTMLElement>("[data-tree-empty]");
  if (!empty) return;

  const sync = (): void => {
    const hasItems = pane.querySelector(".wft-item:not(.wft-root)") !== null;
    empty.hidden = hasItems;
  };
  new MutationObserver(sync).observe(pane, { childList: true, subtree: true });
  sync();

  const input = empty.querySelector<HTMLInputElement>(
    "[data-tree-upload-input]",
  );
  const uploader = new FileUpload(
    { mode: "hub", containerId: pane.id, ...project },
    getCsrfToken,
    () => tree.refresh(),
    showTreeMessage,
  );
  input?.addEventListener("change", () => {
    if (input.files?.length) void uploader.uploadFiles(input.files, "");
  });
  empty.addEventListener("click", (e) => {
    const btn = (e.target as HTMLElement).closest<HTMLElement>(
      "[data-tree-empty-action]",
    );
    if (!btn) return;
    if (btn.dataset.treeEmptyAction === "upload") input?.click();
    else void tree.runAction("new-file", "");
  });
}
