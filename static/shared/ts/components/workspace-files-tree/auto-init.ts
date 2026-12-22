/**
 * Workspace Files Tree - Auto Init
 * Shared auto-initialization for all workspace modules.
 * Reads config from standardized #workspace-project-config element.
 * Modules can register custom handlers via window globals before DOMContentLoaded.
 */

import { escapeHtml } from "@/utils/escape-html";
import type { ProjectSwitchedDetail } from "../../types/index";
import type { TreeItem, WorkspaceMode } from "./types";
import { WorkspaceFilesTree } from "./WorkspaceFilesTree";
import { initHiddenFilesToggle } from "./_HiddenFilesToggle";
import { initGitStatusToggle } from "./_GitStatusToggle";
import { initModuleFilterButtons } from "./_ModuleFilterButtons";
import { initSortToggle } from "./_SortToggle";
import {
  applyDeepLink,
  isReadOnlyMount,
  readTreeMessages,
  watchFileOpens,
  wireEmptyState,
  wireHeaderActions,
} from "./_ProjectTreeUI";
import { wireProjectReset } from "./_ProjectReset";
import {
  initMonitorToggle,
  initRepoMonitor,
  RepoMonitorClient,
} from "../repo-monitor/index";
import {
  FILES_CHANGED_EVENT,
  type FilesChangedDetail,
  type FsEvent,
} from "../repo-monitor/types";
import { highlightChanges } from "./_ChangeHighlight";

declare global {
  interface Window {
    /** Custom file select handler (set by module before DOMContentLoaded) */
    scitexOnFileSelect?: (path: string, item: TreeItem) => void;
    /** Custom tree data loaded handler (set by module before DOMContentLoaded) */
    scitexOnTreeDataLoaded?: (data: TreeItem[]) => void;
    /** Shared tree instance (set by auto-init after initialization) */
    workspaceFilesTree?: WorkspaceFilesTree;
  }
}

/**
 * Wire repo monitor fs_events to tree.refresh() with debounce, then mark the
 * changed entries (_ChangeHighlight.ts; the AI's get an "AI" badge).
 * This replaces polling — the tree updates only when files actually change.
 * The recent-files listing sent on connect (`initial`) is not a change.
 */
function wireRepoMonitorToTree(
  client: RepoMonitorClient,
  tree: WorkspaceFilesTree,
  containerId: string,
): void {
  let debounceTimer: ReturnType<typeof setTimeout> | null = null;
  let pending: FsEvent[] = [];
  const DEBOUNCE_MS = 500;

  client.onEvent((event) => {
    if (event.initial) return;
    pending.push(event);
    if (debounceTimer) clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => {
      const changes = pending;
      pending = [];
      document.dispatchEvent(
        new CustomEvent<FilesChangedDetail>(FILES_CHANGED_EVENT, {
          detail: { changes },
        }),
      );
      tree
        .refresh()
        .then(() => {
          const container = document.getElementById(containerId);
          if (container) highlightChanges(container, changes, agentLabel());
        })
        .catch(console.error);
    }, DEBOUNCE_MS);
  });
}

/** The translated "Updated by AI" (template: #ws-repo-monitor). */
function agentLabel(): string {
  return (
    document.getElementById("ws-repo-monitor")?.dataset.msgAgentChanged ||
    "Updated by AI"
  );
}

/**
 * Try to initialize repo monitor and wire it to the tree.
 * Returns the client if successful, null otherwise.
 */
function initRepoMonitorForTree(
  tree: WorkspaceFilesTree,
  containerId: string,
  username: string,
  slug: string,
): RepoMonitorClient | null {
  const monitorEl = document.getElementById("ws-repo-monitor");
  const projectId = monitorEl?.dataset.projectId;
  if (!projectId) return null;

  const client = initRepoMonitor({ projectId, username, slug });
  if (client) {
    wireRepoMonitorToTree(client, tree, containerId);
  }
  return client;
}

export async function autoInitWorkspaceTree(): Promise<WorkspaceFilesTree | null> {
  const configEl = document.getElementById("workspace-project-config");
  if (!configEl) return null;

  const username = configEl.dataset.username;
  const slug = configEl.dataset.projectSlug;
  if (!username || !slug) return null;

  const mode = (configEl.dataset.mode || "hub") as WorkspaceMode;
  const containerId = configEl.dataset.container || "file-tree";

  // Skip if container element doesn't exist (e.g. three-column layout uses worktree pane instead)
  if (!document.getElementById(containerId)) return null;

  // Opening a file (single click/tap or Enter) calls the module's handler
  const onFileSelect = window.scitexOnFileSelect || (() => {});

  const tree = new WorkspaceFilesTree({
    mode,
    containerId,
    ownerUsername: username,
    projectSlug: slug,
    showFolderActions: true,
    showGitStatus: true,
    onFileSelect,
  });

  await tree.initialize();
  initHiddenFilesToggle(tree);
  initGitStatusToggle(tree);
  initSortToggle(tree);
  initModuleFilterButtons(tree, mode);

  window.workspaceFilesTree = tree;

  // Notify modules that tree is ready
  if (window.scitexOnTreeDataLoaded) {
    const data = tree.getTreeData?.() ?? [];
    window.scitexOnTreeDataLoaded(data);
  }

  // Wire repo monitor → tree refresh (replaces polling)
  initRepoMonitorForTree(tree, containerId, username, slug);

  return tree;
}

/**
 * Initialize WorkspaceFilesTree for [data-workspace-tree] elements.
 * Used by the three-column layout's shared worktree pane.
 * This path is separate from #workspace-project-config (used by hub/scholar/clew).
 */
export async function autoInitWorktreePanes(): Promise<void> {
  const panes = document.querySelectorAll<HTMLElement>("[data-workspace-tree]");
  if (panes.length === 0) return;

  for (const pane of panes) {
    // Ensure the element has an ID for WorkspaceFilesTree containerId
    if (!pane.id) {
      pane.id = "ws-worktree-tree";
    }

    const slug = pane.dataset.projectSlug;
    const username = pane.dataset.username;

    // Initialize repository monitor toggle (always — collapse/expand + localStorage)
    initMonitorToggle();
    // Pane header: New file / New folder, and Reset to initial state.
    const header = pane.closest(".ws-worktree-pane") ?? document;
    wireHeaderActions(header, () => window.workspaceFilesTree);
    wireProjectReset(header);

    let currentMonitorClient: RepoMonitorClient | null = null;

    // Initialize tree if project is already selected
    if (slug && username) {
      const onFileSelect = window.scitexOnFileSelect || (() => {});
      const readerOpenedAFile = watchFileOpens();

      const readOnly = isReadOnlyMount(pane);
      const tree = new WorkspaceFilesTree({
        mode: "hub" as WorkspaceMode,
        containerId: pane.id,
        ownerUsername: username,
        projectSlug: slug,
        showFolderActions: !readOnly,
        showGitStatus: true,
        readOnly,
        messages: readTreeMessages(pane),
        onFileSelect,
      });

      await tree.initialize();
      // Project UI: empty state + /tree/ and /blob/ deep links (_ProjectTreeUI.ts)
      wireEmptyState(pane, tree, {
        ownerUsername: username,
        projectSlug: slug,
      });
      void applyDeepLink(pane, tree, readerOpenedAFile);

      initHiddenFilesToggle(tree);
      initGitStatusToggle(tree);
      initSortToggle(tree);
      initModuleFilterButtons(tree, "hub");

      window.workspaceFilesTree = tree;

      // Notify modules that tree is ready
      if (window.scitexOnTreeDataLoaded) {
        const data = tree.getTreeData?.() ?? [];
        window.scitexOnTreeDataLoaded(data);
      }

      // Wire repo monitor → tree refresh (replaces polling)
      currentMonitorClient = initRepoMonitorForTree(
        tree,
        pane.id,
        username,
        slug,
      );
    } else {
      // No project at page load — show empty state (replaced on project switch)
      pane.innerHTML = `<div class="ws-worktree-empty">
        <i class="fas fa-folder"></i>
        <span>No project selected</span>
      </div>`;
    }

    // Listen for project switch — (re)initialize tree + repo monitor
    // Registered unconditionally so switching works even when no initial project is set
    window.addEventListener("scitex:project-switched", (async (
      e: CustomEvent<ProjectSwitchedDetail>,
    ) => {
      const newProjectSlug = e.detail.projectSlug;
      const newOwnerUsername = e.detail.ownerUsername || username || "";
      if (!newProjectSlug) return;

      // Update DOM data attributes
      pane.dataset.projectSlug = newProjectSlug;
      pane.dataset.username = newOwnerUsername;
      // The header selector switches among the user's OWN projects; a
      // read-only flag rendered for the previous project no longer applies.
      delete pane.dataset.readOnly;

      // Update sidebar title (worktree pane)
      const worktreePane =
        pane.closest(".ws-worktree-pane") || pane.parentElement?.parentElement;
      const titleSelectors = [
        ".stx-shell-sidebar__title-expanded",
        ".stx-shell-sidebar__title-full",
      ];
      for (const sel of titleSelectors) {
        const titleEl = worktreePane?.querySelector(sel) as HTMLElement;
        if (titleEl) {
          titleEl.innerHTML = `<i class="fas fa-folder-open"></i> ${escapeHtml(newOwnerUsername)}/${escapeHtml(newProjectSlug)}`;
        }
      }
      // Also update collapsed title
      const collapsedTitle = worktreePane?.querySelector(
        ".stx-shell-sidebar__title",
      ) as HTMLElement;
      if (collapsedTitle) {
        collapsedTitle.textContent = `${newOwnerUsername}/${newProjectSlug}`;
      }

      // Update project ID on config elements (used by viewer's getProjectId())
      const configEl = document.getElementById("workspace-project-config");
      if (configEl) {
        configEl.dataset.projectId = e.detail.projectId;
        configEl.dataset.projectSlug = newProjectSlug;
        configEl.dataset.username = newOwnerUsername;
      }

      // Update repo monitor project ID
      const monitorEl = document.getElementById("ws-repo-monitor");
      if (monitorEl) {
        monitorEl.dataset.projectId = e.detail.projectId;
      }

      // Destroy old tree and create new one
      pane.innerHTML = "";
      const newTree = new WorkspaceFilesTree({
        mode: "hub" as WorkspaceMode,
        containerId: pane.id,
        ownerUsername: newOwnerUsername,
        projectSlug: newProjectSlug,
        showFolderActions: true,
        showGitStatus: true,
        messages: readTreeMessages(pane),
        onFileSelect: window.scitexOnFileSelect || (() => {}),
      });

      await newTree.initialize();
      initHiddenFilesToggle(newTree);
      initGitStatusToggle(newTree);
      initSortToggle(newTree);
      initModuleFilterButtons(newTree, "hub");
      window.workspaceFilesTree = newTree;

      // Disconnect old monitor, wire new one
      if (currentMonitorClient) {
        currentMonitorClient.disconnect();
      }
      currentMonitorClient = initRepoMonitorForTree(
        newTree,
        pane.id,
        newOwnerUsername,
        newProjectSlug,
      );
    }) as EventListener);
  }
}

// Auto-run on DOMContentLoaded
if (typeof document !== "undefined") {
  document.addEventListener("DOMContentLoaded", () => {
    // Monitor toggle works even without a tree — always init
    initMonitorToggle();
    // Primary init: module-owned trees via #workspace-project-config (hub, scholar, clew)
    autoInitWorkspaceTree();
    // Secondary init: shared worktree pane in three-column layout via [data-workspace-tree]
    autoInitWorktreePanes();
  });
}
