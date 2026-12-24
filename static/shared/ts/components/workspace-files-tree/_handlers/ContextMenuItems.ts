/**
 * ContextMenuItems - Menu item builders for file tree context menu
 *
 * Builds the item arrays for root, file, and submenu contexts.
 */

import type { ContextMenuItem, GitCounts } from "./ContextMenuHandler";
import { gradeLevels, levelIcon, levelTitle } from "../../../utils/grade-levels";
import { word } from "../../../utils/page-words";
import { GRADE_ACTION_PREFIX } from "../_FileGrade";

/** Helper: append " (N)" suffix from *from* items on (default: more than one) */
function multi(label: string, count: number, from = 2): string {
  return count >= from ? `${label} (${count})` : label;
}

/** Git submenu items for a file/folder context */
export function buildGitFileSubmenu(n: number): ContextMenuItem[] {
  return [
    {
      label: multi(word("Stage"), n),
      icon: "fa-plus",
      action: "git-stage",
      cssClass: "context-git-stage",
    },
    {
      label: multi(word("Unstage"), n),
      icon: "fa-minus",
      action: "git-unstage",
      cssClass: "context-git-unstage",
    },
    {
      label: multi(word("Discard"), n),
      icon: "fa-undo",
      action: "git-discard",
      cssClass: "context-git-discard",
    },
    { label: "", action: "", separator: true },
    {
      label: word("History"),
      icon: "fa-history",
      action: "git-history",
      cssClass: "context-git-history",
    },
    {
      label: word("Diff"),
      icon: "fa-code-compare",
      action: "git-diff",
      cssClass: "context-git-diff",
    },
  ];
}

/** Grade submenu: which AI may receive the file or folder (hub.files.grade). */
export function buildGradeSubmenu(n: number): ContextMenuItem[] {
  return gradeLevels().map(({ id }) => ({
    label: multi(levelTitle(id), n),
    icon: levelIcon(id),
    action: GRADE_ACTION_PREFIX + id,
    cssClass: `context-grade context-grade-${id}`,
  }));
}

/** Git submenu items for root (empty space) context */
export function buildGitRootSubmenu(gc: GitCounts): ContextMenuItem[] {
  return [
    {
      label: multi(word("Stage All"), gc.unstaged, 1),
      icon: "fa-plus",
      action: "git-stage-all",
      cssClass: "context-git-stage",
    },
    {
      label: multi(word("Unstage All"), gc.staged, 1),
      icon: "fa-minus",
      action: "git-unstage-all",
      cssClass: "context-git-unstage",
    },
    { label: "", action: "", separator: true },
    {
      label: `${multi(word("Commit"), gc.staged, 1)}...`,
      icon: "fa-check",
      action: "git-commit",
      cssClass: "context-git-stage",
    },
    {
      label: `${multi(word("Commit & Push"), gc.staged, 1)}...`,
      icon: "fa-upload",
      action: "git-commit-push",
      cssClass: "context-git-history",
    },
    { label: "", action: "", separator: true },
    {
      label: word("Push"),
      icon: "fa-cloud-arrow-up",
      action: "git-push",
      cssClass: "context-git-history",
    },
    {
      label: word("Pull"),
      icon: "fa-cloud-arrow-down",
      action: "git-pull",
      cssClass: "context-git-history",
    },
  ];
}

/** Bring files in from the person's own computer. */
function buildAddItems(): ContextMenuItem[] {
  return [
    {
      label: word("Add files"),
      icon: "fa-upload",
      action: "add-files",
      cssClass: "context-add-files",
    },
    {
      label: word("Add a folder"),
      icon: "fa-folder-open",
      action: "add-folder",
      cssClass: "context-add-folder",
    },
  ];
}

/** Build root context menu (right-click on empty space) */
export function buildRootMenuItems(
  hasClipboard: boolean,
  canUndo: boolean,
  canRedo: boolean,
  gc: GitCounts,
): ContextMenuItem[] {
  return [
    ...buildAddItems(),
    { label: "", action: "", separator: true },
    {
      label: word("New File"),
      icon: "fa-file",
      action: "new-file",
      cssClass: "context-new-file",
    },
    {
      label: word("New Folder"),
      icon: "fa-folder",
      action: "new-folder",
      cssClass: "context-new-folder",
    },
    { label: "", action: "", separator: true },
    {
      label: word("Paste"),
      icon: "fa-paste",
      action: "paste",
      shortcut: "Ctrl+V",
      disabled: !hasClipboard,
    },
    { label: "", action: "", separator: true },
    {
      label: word("Undo"),
      icon: "fa-undo",
      action: "undo",
      shortcut: "Ctrl+Z",
      disabled: !canUndo,
    },
    {
      label: word("Redo"),
      icon: "fa-redo",
      action: "redo",
      shortcut: "Ctrl+Y",
      disabled: !canRedo,
    },
    { label: "", action: "", separator: true },
    {
      label: "Git",
      icon: "fa-code-branch",
      action: "",
      cssClass: "context-git-submenu",
      children: buildGitRootSubmenu(gc),
    },
    { label: "", action: "", separator: true },
    {
      label: word("Filter"),
      icon: "fa-search",
      action: "filter",
      shortcut: "Ctrl+K",
    },
    { label: word("Refresh"), icon: "fa-refresh", action: "refresh" },
  ];
}

/** Runnable file extensions */
const RUNNABLE_EXTS = [".py", ".sh", ".js"];

/** Build file/folder context menu */
export function buildFileMenuItems(
  n: number,
  isDir: boolean,
  currentPath: string | null,
  hasClipboard: boolean,
  canUndo: boolean,
  canRedo: boolean,
): ContextMenuItem[] {
  const items: ContextMenuItem[] = [];

  // Run — only for executable file types (not directories, single selection)
  if (!isDir && n <= 1 && currentPath) {
    const ext = currentPath.substring(currentPath.lastIndexOf("."));
    if (RUNNABLE_EXTS.includes(ext)) {
      items.push({
        label: word("Run"),
        icon: "fa-play",
        action: "run-file",
        cssClass: "context-run-file",
      });
      items.push({ label: "", action: "", separator: true });
    }
  }

  // Clipboard
  items.push(
    {
      label: multi(word("Cut"), n),
      icon: "fa-cut",
      action: "cut",
      shortcut: "Ctrl+X",
    },
    {
      label: multi(word("Copy"), n),
      icon: "fa-copy",
      action: "copy",
      shortcut: "Ctrl+C",
    },
    {
      label: word("Paste"),
      icon: "fa-paste",
      action: "paste",
      shortcut: "Ctrl+V",
      disabled: !hasClipboard,
    },
  );
  items.push({ label: "", action: "", separator: true });

  // Rename / Delete
  if (n <= 1) {
    items.push({
      label: word("Rename"),
      icon: "fa-pen",
      action: "rename",
      shortcut: "F2",
      cssClass: "context-rename",
    });
  }
  items.push({
    label: multi(word("Delete"), n),
    icon: "fa-trash",
    action: "delete",
    shortcut: "Del",
    cssClass: "context-delete",
  });
  items.push({ label: "", action: "", separator: true });

  // Download / Symlink
  items.push(
    { label: multi(word("Download"), n), icon: "fa-download", action: "download" },
    {
      label: multi(word("Create Symlink"), n),
      icon: "fa-link",
      action: "create-symlink",
    },
  );

  // Bundle operations for .figz and .pltz files
  if (
    n <= 1 &&
    currentPath &&
    (currentPath.endsWith(".figz") || currentPath.endsWith(".pltz"))
  ) {
    items.push({
      label: word("Extract Bundle"),
      icon: "fa-folder-open",
      action: "extract-bundle",
      cssClass: "context-extract-bundle",
    });
  }

  // ── SECTION DIVIDER ──
  items.push({
    label: "",
    action: "",
    separator: true,
    cssClass: "context-section-divider",
  });

  // Add from the computer, new file/folder
  items.push(
    ...buildAddItems(),
    {
      label: word("New File"),
      icon: "fa-file",
      action: "new-file",
      cssClass: "context-new-file",
    },
    {
      label: word("New Folder"),
      icon: "fa-folder",
      action: "new-folder",
      cssClass: "context-new-folder",
    },
  );
  items.push({ label: "", action: "", separator: true });

  // Git submenu
  items.push({
    label: "Git",
    icon: "fa-code-branch",
    action: "",
    cssClass: "context-git-submenu",
    children: buildGitFileSubmenu(n),
  });

  // Material grade (a page that states no levels offers none)
  const grades = buildGradeSubmenu(n);
  if (grades.length) {
    items.push({
      label: word("Grade"),
      icon: "fa-shield-alt", // the Hub loads Font Awesome 6.0.0, where shield-halved renders nothing
      action: "",
      cssClass: "context-grade-submenu",
      children: grades,
    });
  }

  // Tools
  items.push({
    label: "Clew",
    icon: "fa-fingerprint",
    action: "clew",
    cssClass: "context-clew",
  });
  items.push({ label: "", action: "", separator: true });

  // Utility
  items.push(
    {
      label: word("Undo"),
      icon: "fa-undo",
      action: "undo",
      shortcut: "Ctrl+Z",
      disabled: !canUndo,
    },
    {
      label: word("Redo"),
      icon: "fa-redo",
      action: "redo",
      shortcut: "Ctrl+Y",
      disabled: !canRedo,
    },
  );
  items.push({ label: "", action: "", separator: true });
  items.push({
    label: word("Filter"),
    icon: "fa-search",
    action: "filter",
    shortcut: "Ctrl+K",
  });

  return items;
}
