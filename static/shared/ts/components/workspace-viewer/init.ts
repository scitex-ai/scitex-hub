/**
 * Workspace Viewer - Auto Init
 * Initializes the shared viewer pane and wires it to the file tree.
 * Listens for file-select events from the worktree pane.
 */

import type { ProjectSwitchedDetail } from "../../types/index";
import {
  FILES_CHANGED_EVENT,
  type FilesChangedDetail,
} from "../repo-monitor/types";
import { WorkspaceViewer } from "./index";
import { shownFile, shownFileAction } from "./_follow-changes";

declare global {
  interface Window {
    workspaceViewer?: WorkspaceViewer;
  }
}

function getProjectId(): string {
  // Try WRITER_CONFIG (writer page)
  const writerConfig = (window as any).WRITER_CONFIG;
  if (writerConfig?.projectId) return String(writerConfig.projectId);

  // Try workspace-project-config (hub, scholar, clew) — has project_id data attr
  const configEl = document.getElementById("workspace-project-config");
  if (configEl?.dataset.projectId) return configEl.dataset.projectId;

  // Try project-data (console, project detail)
  const projectData = document.getElementById("project-data");
  if (projectData?.dataset.projectId) return projectData.dataset.projectId;

  // Try worktree tree element data attributes
  const worktreeTree = document.getElementById("ws-worktree-tree");
  if (worktreeTree?.dataset.projectId) return worktreeTree.dataset.projectId;

  return "";
}

function initWorkspaceViewer(): void {
  const tabsContainer = document.getElementById("ws-viewer-tabs");
  const monacoContainer = document.getElementById("ws-viewer-monaco");
  const mediaContainer = document.getElementById("ws-viewer-media");
  const emptyState = document.getElementById("ws-viewer-empty");

  if (!tabsContainer || !monacoContainer || !mediaContainer) return;

  const previewContainer =
    document.getElementById("ws-viewer-preview") ?? undefined;
  const modeToggle =
    document.getElementById("ws-viewer-mode-toggle") ?? undefined;

  const pane = document.getElementById("ws-viewer-sidebar");
  const saveButton =
    document.querySelector<HTMLButtonElement>("[data-viewer-save]") ??
    undefined;

  const viewer = new WorkspaceViewer({
    tabsContainer,
    monacoContainer,
    mediaContainer,
    previewContainer,
    modeToggle,
    saveButton,
    project: {
      owner: pane?.dataset.owner ?? "",
      slug: pane?.dataset.slug ?? "",
    },
    storageKey: "ws-viewer",
  });

  const projectId = getProjectId();
  if (projectId) viewer.setProjectId(projectId);

  window.workspaceViewer = viewer;

  // Show empty state until a file is opened
  if (emptyState) emptyState.style.display = "";

  // Wire keyboard shortcuts button (no inline onclick)
  const shortcutsBtn = document.getElementById("ws-viewer-shortcuts-btn");
  shortcutsBtn?.addEventListener("click", () => {
    (window as any).toggleShortcutsModal?.();
  });

  // Listen for file-open events from ANY tree container (a single click/tap
  // or Enter on a file, or a /blob/ deep link).
  document.addEventListener("file-open", ((e: CustomEvent) => {
    const path = e.detail?.path;
    if (path) {
      openFileInViewer(viewer, path, emptyState);
    }
  }) as EventListener);

  // Also support legacy workspace-file-open event
  document.addEventListener("workspace-file-open", ((e: CustomEvent) => {
    const path = e.detail?.path;
    if (path) {
      openFileInViewer(viewer, path, emptyState);
    }
  }) as EventListener);

  // Close or reload the shown file when it changes on disk (_follow-changes.ts).
  document.addEventListener(FILES_CHANGED_EVENT, ((
    e: CustomEvent<FilesChangedDetail>,
  ) => {
    const shown = shownFile(document.getElementById("ws-viewer-sidebar"));
    const action = shownFileAction(shown, e.detail?.changes ?? []);
    if (action === "close") viewer.closeFile(shown);
    if (action === "reload") void viewer.reloadFile(shown);
  }) as EventListener);

  // Update projectId when project is switched via header dropdown
  window.addEventListener("scitex:project-switched", ((
    e: CustomEvent<ProjectSwitchedDetail>,
  ) => {
    if (e.detail.projectId) {
      viewer.setProjectId(e.detail.projectId, {
        owner: e.detail.ownerUsername,
        slug: e.detail.projectSlug,
      });
    }
  }) as EventListener);
}

function openFileInViewer(
  viewer: WorkspaceViewer,
  path: string,
  emptyState: HTMLElement | null,
): void {
  const sidebar = document.getElementById("ws-viewer-sidebar");

  // Tapping the file that is already open keeps it open. (This used to
  // collapse the viewer, which made sense only while opening needed a
  // double-click; with a single tap it hid the file on the second tap.)
  const activeFile = shownFile(sidebar);
  const isCollapsed = sidebar?.classList.contains("collapsed");
  if (activeFile === path && !isCollapsed) return;

  // Hide empty state
  if (emptyState) emptyState.style.display = "none";

  // Auto-expand viewer pane if collapsed
  if (sidebar?.classList.contains("collapsed")) {
    sidebar.classList.remove("collapsed");
    const savedWidth = localStorage.getItem("ws-viewer-width");
    sidebar.style.width = savedWidth ? `${savedWidth}px` : "480px";
  }

  void viewer.openFile(path);

  // Track file open in navigation history (debounced for rapid clicks)
  window._appNav?.push({ file: path });
}

// Restore file on back/forward navigation
function registerNavRestore(): void {
  window._appNav?.onRestore((state) => {
    if (state.file && window.workspaceViewer) {
      const emptyState = document.getElementById("ws-viewer-empty");
      openFileInViewer(window.workspaceViewer, state.file, emptyState);
    }
  });
}

// Global run-file handler: sends ./path to the Console terminal pane
function registerRunFileHandler(): void {
  document.addEventListener("run-file", ((e: CustomEvent) => {
    const path = e.detail?.path;
    if (!path) return;
    const cmd = path.startsWith("/") ? path : `./${path}`;
    const ai = (window as any).scitexAI;
    if (ai?.sendToTerminal) {
      ai.sendToTerminal(`${cmd}\r`);
    } else {
      console.warn("[run-file] No terminal available");
    }
  }) as EventListener);
}

// Auto-run on DOMContentLoaded
if (typeof document !== "undefined") {
  document.addEventListener("DOMContentLoaded", () => {
    initWorkspaceViewer();
    registerNavRestore();
    registerRunFileHandler();
  });
}
