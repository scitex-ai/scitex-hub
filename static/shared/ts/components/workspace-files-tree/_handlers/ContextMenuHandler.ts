/**
 * ContextMenuHandler - Right-click context menu for file tree
 *
 * Thin orchestrator: delegates item building to ContextMenuItems,
 * handles DOM creation, positioning, submenus, and click dispatch.
 */

import { buildRootMenuItems, buildFileMenuItems } from "./ContextMenuItems";
import { filterReadOnlyMenu } from "../_ReadOnly";

export interface ContextMenuItem {
  label: string;
  icon?: string;
  action: string;
  shortcut?: string;
  disabled?: boolean;
  separator?: boolean;
  /** CSS class names, space-separated. */
  cssClass?: string;
  children?: ContextMenuItem[];
}

export interface GitStatus {
  status: string; // 'M', 'A', 'D', '??', 'R', 'C'
  staged: boolean;
}

export interface GitCounts {
  staged: number;
  unstaged: number; // modified + untracked
}

/** A part of a menu row. Labels are text, never HTML: some hold a host's names. */
function span(className: string, content: string | HTMLElement): HTMLSpanElement {
  const el = document.createElement("span");
  el.className = className;
  el.append(content);
  return el;
}

function icon(name?: string): HTMLElement | "" {
  if (!name) return "";
  const el = document.createElement("i");
  el.className = `fas ${name}`;
  return el;
}

/**
 * Add an item's space-separated class names. classList.add takes one token
 * per argument and throws on a space, which once broke every right-click
 * menu of the file tree (the Grade submenu's two classes).
 */
export function addClasses(el: Element, cssClass: string | undefined): void {
  const names = (cssClass ?? "").split(/\s+/).filter(Boolean);
  if (names.length) el.classList.add(...names);
}

export class ContextMenuHandler {
  private menuElement: HTMLDivElement | null = null;
  private currentPath: string | null = null;
  private currentGitStatus: GitStatus | null = null;
  private onAction: (action: string, path: string) => void;
  private hasClipboard: () => boolean;
  private isDirectory: (path: string) => boolean;
  private canUndo: () => boolean;
  private canRedo: () => boolean;
  private getSelectedCount: () => number;
  private isInSelection: (path: string) => boolean;
  private getGitCounts: () => GitCounts;
  private showTimestamp: number = 0;
  private readOnly = false;

  constructor(
    onAction: (action: string, path: string) => void,
    hasClipboard: () => boolean,
    isDirectory: (path: string) => boolean,
    canUndo: () => boolean = () => false,
    canRedo: () => boolean = () => false,
    getSelectedCount: () => number = () => 0,
    isInSelection: (path: string) => boolean = () => false,
    getGitCounts: () => GitCounts = () => ({ staged: 0, unstaged: 0 }),
  ) {
    this.onAction = onAction;
    this.hasClipboard = hasClipboard;
    this.isDirectory = isDirectory;
    this.canUndo = canUndo;
    this.canRedo = canRedo;
    this.getSelectedCount = getSelectedCount;
    this.isInSelection = isInSelection;
    this.getGitCounts = getGitCounts;

    document.addEventListener("mousedown", (e) => {
      if (!this.menuElement) return;
      if (this.menuElement.contains(e.target as Node)) return;
      if (Date.now() - this.showTimestamp < 100) return;
      this.hide();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") this.hide();
    });
  }

  /** Show context menu at position */
  show(
    x: number,
    y: number,
    path: string,
    isDir: boolean,
    gitStatus?: GitStatus,
  ): void {
    this.hide();
    this.currentPath = path;
    this.currentGitStatus = gitStatus || null;
    this.showTimestamp = Date.now();

    const selCount = this.isInSelection(path) ? this.getSelectedCount() : 1;
    const items = this.getMenuItems(isDir, path === "", selCount);
    this.menuElement = this.createMenu(items);

    this.menuElement.style.position = "fixed";
    this.menuElement.style.left = `${x}px`;
    this.menuElement.style.top = `${y}px`;
    this.menuElement.style.zIndex = "99999";

    document.body.appendChild(this.menuElement);
    this.menuElement.offsetHeight; // Force render

    // Adjust if menu goes off screen
    const rect = this.menuElement.getBoundingClientRect();
    if (rect.right > window.innerWidth) {
      this.menuElement.style.left = `${window.innerWidth - rect.width - 10}px`;
    }
    if (rect.bottom > window.innerHeight) {
      this.menuElement.style.top = `${window.innerHeight - rect.height - 10}px`;
    }
  }

  /** Show context menu for root/empty space */
  showForRoot(x: number, y: number): void {
    this.show(x, y, "", true, undefined);
  }

  /** Hide context menu */
  hide(): void {
    if (this.menuElement) {
      this.menuElement.remove();
      this.menuElement = null;
    }
    this.currentPath = null;
  }

  /** Delegate to item builders */
  private getMenuItems(
    isDir: boolean,
    isRoot: boolean,
    selCount: number,
  ): ContextMenuItem[] {
    const items = this.buildMenuItems(isDir, isRoot, selCount);
    return this.readOnly ? filterReadOnlyMenu(items) : items;
  }

  /** Read-only trees show only reading actions (download, filter, history…). */
  setReadOnly(readOnly: boolean): void {
    this.readOnly = readOnly;
  }

  private buildMenuItems(
    isDir: boolean,
    isRoot: boolean,
    selCount: number,
  ): ContextMenuItem[] {
    if (isRoot) {
      return buildRootMenuItems(
        this.hasClipboard(),
        this.canUndo(),
        this.canRedo(),
        this.getGitCounts(),
      );
    }
    return buildFileMenuItems(
      selCount,
      isDir,
      this.currentPath,
      this.hasClipboard(),
      this.canUndo(),
      this.canRedo(),
    );
  }

  /** Create menu DOM element (recursive for submenus) */
  private createMenu(items: ContextMenuItem[]): HTMLDivElement {
    const menu = document.createElement("div");
    menu.className = "wft-context-menu";

    for (const item of items) {
      if (item.separator) {
        const sep = document.createElement("div");
        sep.className = "wft-context-separator";
        addClasses(sep, item.cssClass);
        menu.appendChild(sep);
        continue;
      }

      // Submenu item
      if (item.children && item.children.length > 0) {
        menu.appendChild(this.createSubmenuItem(item));
        continue;
      }

      menu.appendChild(this.createMenuItem(item));
    }

    return menu;
  }

  /** Create a submenu wrapper with hover-expand */
  private createSubmenuItem(item: ContextMenuItem): HTMLDivElement {
    const wrap = document.createElement("div");
    wrap.className = "wft-context-submenu-wrap";

    const trigger = document.createElement("div");
    trigger.className = "wft-context-item wft-context-submenu-trigger";
    addClasses(trigger, item.cssClass);
    trigger.append(
      span("wft-context-icon", icon(item.icon)),
      span("wft-context-label", item.label),
      span("wft-context-arrow", icon("fa-chevron-right")),
    );

    const submenu = this.createMenu(item.children!);
    submenu.classList.add("wft-context-submenu");

    wrap.appendChild(trigger);
    wrap.appendChild(submenu);

    // Position submenu on hover
    wrap.addEventListener("mouseenter", () => {
      const triggerRect = wrap.getBoundingClientRect();
      const subRect = submenu.getBoundingClientRect();
      let left = triggerRect.width - 4;
      if (triggerRect.right + subRect.width > window.innerWidth) {
        left = -subRect.width + 4;
      }
      submenu.style.left = `${left}px`;

      let top = 0;
      if (triggerRect.top + subRect.height > window.innerHeight) {
        top = window.innerHeight - triggerRect.top - subRect.height - 8;
      }
      submenu.style.top = `${top}px`;
    });

    return wrap;
  }

  /** Create a single clickable menu item */
  private createMenuItem(item: ContextMenuItem): HTMLDivElement {
    const el = document.createElement("div");
    el.className = "wft-context-item";
    if (item.disabled) el.classList.add("disabled");
    addClasses(el, item.cssClass);

    el.append(
      span("wft-context-icon", icon(item.icon)),
      span("wft-context-label", item.label),
    );
    if (item.shortcut) el.append(span("wft-context-shortcut", item.shortcut));

    if (!item.disabled) {
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        if (this.currentPath !== null) {
          this.onAction(item.action, this.currentPath);
        }
        this.hide();
      });
    }

    return el;
  }
}
