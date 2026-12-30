/**
 * WorkspaceViewer - Coordinates tab management and file viewing.
 *
 * Responsibilities:
 * - Open/close files via TabManager
 * - Route to Monaco (text) or a dedicated media viewer (images, PDF, CSV, etc.)
 * - Lazy-load Monaco editor; fall back to <pre> when unavailable
 * - Manage show/hide of monacoContainer vs mediaContainer vs previewContainer
 * - Edit / Preview mode toggle for previewable files. Markdown opens
 *   RENDERED (sanitised, _MarkdownPreview.ts) with a Raw toggle; the choice is
 *   remembered separately from the other previewable types.
 * - A file that fails to load shows a not-found / error state, never an
 *   editor holding the error text (_file-state.ts).
 * - Only the most recently requested file is drawn. Loads overlap (a tab
 *   restored at page load is still fetching when the reader taps another
 *   file); without this the slower response won and the viewer showed a
 *   file the reader did not pick, under the tab of the one they did.
 * - Text is edited and saved by whoever may change the project (_Draft.ts); any
 *   other kind of file says it can be downloaded or replaced (_BinaryBar.ts).
 */

import { fetchTextFile, showLoadFailure, type FetchLike } from "./_file-state";
import { noteEncoding } from "../../utils/decode-text";
import { word } from "../../utils/page-words";
import { binaryBar } from "./_BinaryBar";
import { wireDoubleClick } from "./_DoubleClick";
import { Draft } from "./_Draft";
import { MarkdownPreviewPanel } from "./_MarkdownPreview";
import {
  markdownLabel,
  plainLabel,
  showLabel,
  toggleLabel,
} from "./_ModeLabel";
import { loadMonaco } from "./_monaco-loader";
import { TabManager } from "./_TabManager";
import { ViewerRouter } from "./_ViewerRouter";
import {
  detectFileType,
  detectShebang,
  FILENAME_LANGUAGE_MAP,
  LANGUAGE_MAP,
  type TabInfo,
} from "./types";

type ViewMode = "edit" | "preview";

/** Markdown's own remembered mode; rendered unless the reader chose Raw. */
const MD_MODE_KEY = "ws-viewer-md-mode";

function isMarkdown(filePath: string): boolean {
  return /\.(md|markdown)$/i.test(filePath);
}

function readStorage(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStorage(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* storage unavailable: keep the in-memory choice */
  }
}

function createViewerPlaceholder(
  label: string,
  detail: string,
  code = false,
): HTMLElement {
  const placeholder = document.createElement("div");
  placeholder.className = "ws-viewer-placeholder";
  const paragraph = document.createElement("p");
  paragraph.appendChild(document.createTextNode(label));
  const value = document.createElement(code ? "code" : "span");
  value.textContent = detail;
  paragraph.appendChild(value);
  placeholder.appendChild(paragraph);
  return placeholder;
}

/** Extensions that support edit (Monaco) + preview (rendered) toggle */
const PREVIEWABLE_EXTENSIONS = new Set([
  ".md",
  ".mmd",
  ".mermaid",
  ".dot",
  ".gv",
  ".csv",
  ".tsv",
]);

function isPreviewable(filePath: string): boolean {
  const ext = filePath.substring(filePath.lastIndexOf(".")).toLowerCase();
  return PREVIEWABLE_EXTENSIONS.has(ext);
}

export interface ProjectName {
  owner: string;
  slug: string;
}

export interface WorkspaceViewerConfig {
  tabsContainer: HTMLElement;
  monacoContainer: HTMLElement;
  mediaContainer: HTMLElement;
  previewContainer?: HTMLElement;
  modeToggle?: HTMLElement;
  /** The Save button; it is there for whoever may change the project. */
  saveButton?: HTMLButtonElement;
  /** Whose project is open. */
  project?: ProjectName;
  storageKey?: string;
  getFileUrl?: (filePath: string, raw?: boolean, download?: boolean) => string;
  /** Fetch used for text files; defaults to window.fetch. */
  fetchImpl?: FetchLike;
}

export class WorkspaceViewer {
  private tabManager: TabManager;
  private router: ViewerRouter;
  private monacoContainer: HTMLElement;
  private mediaContainer: HTMLElement;
  private previewContainer: HTMLElement | null;
  private previewPanel: MarkdownPreviewPanel | null = null;
  private modeToggle: HTMLElement | null;
  private viewMode: ViewMode = "edit";
  private projectId: string = "";
  private tabsContainer: HTMLElement;
  private monacoEditor: any = null;
  private fetchImpl: FetchLike;
  private canEdit: boolean;
  private project: ProjectName;
  private draft: Draft;
  /** Text of the file last loaded into the editor, for the markdown render. */
  private loadedText: { path: string; content: string } | null = null;
  /** Bumped by every load; a load that is no longer the latest draws nothing. */
  private loadSeq = 0;
  private getFileUrl: (
    filePath: string,
    raw?: boolean,
    download?: boolean,
  ) => string;

  constructor(config: WorkspaceViewerConfig) {
    this.tabsContainer = config.tabsContainer;
    this.monacoContainer = config.monacoContainer;
    this.mediaContainer = config.mediaContainer;
    this.previewContainer = config.previewContainer ?? null;
    this.modeToggle = config.modeToggle ?? null;
    this.fetchImpl = config.fetchImpl ?? ((url: string) => fetch(url));
    this.canEdit = !!config.saveButton;
    this.project = config.project ?? { owner: "", slug: "" };
    this.draft = new Draft(config.saveButton ?? null);

    this.getFileUrl =
      config.getFileUrl ??
      ((filePath, raw, download) => {
        const base = `/api/workspace/file-content/${filePath}`;
        const params = new URLSearchParams();
        if (this.projectId) params.set("project_id", this.projectId);
        if (raw) params.set("raw", "true");
        if (download) params.set("download", "true");
        return `${base}?${params.toString()}`;
      });

    if (this.previewContainer) {
      this.previewPanel = new MarkdownPreviewPanel(this.previewContainer);
    }

    // Restore saved view mode
    const savedMode = readStorage("ws-viewer-mode") as ViewMode | null;
    if (savedMode && ["edit", "preview"].includes(savedMode)) {
      this.viewMode = savedMode;
    }

    this.initModeToggle();
    wireDoubleClick(
      [this.monacoContainer, this.mediaContainer, this.previewContainer],
      this.tabsContainer,
      () => {
        const active = this.tabManager.getActiveTab();
        if (active && isPreviewable(active)) this.switchMode();
      },
    );
    this.router = new ViewerRouter();

    this.tabManager = new TabManager({
      container: config.tabsContainer,
      storageKey: config.storageKey ?? "ws-viewer-tabs",
      onSwitch: (path) => this.handleTabSwitch(path),
      mayClose: () => this.draft.mayLeave(),
      onClose: (path) => this.handleTabClose(path),
    });
  }

  setProjectId(id: string, project = this.project): void {
    this.projectId = id;
    this.project = project;
    if (this.previewPanel) this.previewPanel.setProjectId(id);
  }

  /** Open *filePath*; false when the person stays with an unsaved file. */
  async openFile(filePath: string): Promise<boolean> {
    if (!this.draft.mayLeave()) return false;
    this.draft.forget();
    const fileType = detectFileType(filePath);
    const title = filePath.split("/").pop() || filePath;
    const tabInfo: TabInfo = { path: filePath, title, fileType };
    this.tabManager.openTab(tabInfo);
    await this.renderFile(filePath);
    this.updateActiveFileHint(filePath, fileType);
    return true;
  }

  /** The file changed on the disk. What the person typed stays. */
  async reloadFile(filePath: string): Promise<void> {
    if (!this.draft.changed) await this.openFile(filePath);
  }

  /** The file is gone from the disk. */
  closeFile(filePath: string): void {
    this.tabManager.closeTab(filePath);
  }

  destroy(): void {
    this.router.destroyAll();
    if (this.monacoEditor) {
      try {
        this.monacoEditor.dispose();
      } catch {
        /* ignore */
      }
      this.monacoEditor = null;
    }
  }

  // --- Private ---

  private async handleTabSwitch(path: string): Promise<void> {
    await this.renderFile(path);
    this.updateActiveFileHint(path, detectFileType(path));
  }

  private handleTabClose(_path: string): void {
    this.draft.forget();
    if (!this.tabManager.getActiveTab()) {
      this.monacoContainer.style.display = "none";
      this.mediaContainer.style.display = "none";
      if (this.previewContainer) this.previewContainer.style.display = "none";
      this.updateActiveFileHint("", "text");
      // Show empty state
      const emptyState = document.getElementById("ws-viewer-empty");
      if (emptyState) emptyState.style.display = "";
    }
  }

  /** Update data-ai-viewer-active so AI agents know the current file. */
  private updateActiveFileHint(filePath: string, fileType: string): void {
    const sidebar = document.getElementById("ws-viewer-sidebar");
    if (sidebar) {
      sidebar.dataset.aiViewerActive = filePath
        ? `${filePath} (${fileType})`
        : "";
    }
  }

  private async renderFile(filePath: string): Promise<void> {
    const previewable = isPreviewable(filePath);
    const fileType = detectFileType(filePath);

    if (isMarkdown(filePath)) {
      this.viewMode = readStorage(MD_MODE_KEY) === "edit" ? "edit" : "preview";
      this.showModeToggle(true, fileType);
      if (!(await this.showTextFile(filePath))) return;
      if (this.viewMode === "preview") await this.applyViewMode(filePath);
      return;
    }

    this.showModeToggle(previewable, fileType);

    // Previewable media types (mermaid, graphviz, csv) go through Monaco in edit mode
    if (previewable && fileType !== "text") {
      if (this.viewMode === "edit") {
        await this.showTextFile(filePath);
      } else {
        await this.showMediaFile(filePath);
      }
      return;
    }

    if (fileType === "text") {
      await this.showTextFile(filePath);
    } else {
      await this.showMediaFile(filePath);
    }
  }

  /**
   * Load a text file into the editor. False when it failed, or
   * when a later load superseded it before it arrived.
   */
  private async showTextFile(filePath: string): Promise<boolean> {
    const seq = ++this.loadSeq;
    const load = await fetchTextFile(
      this.getFileUrl(filePath, true, false),
      this.fetchImpl,
    );
    if (seq !== this.loadSeq) return false;
    if (load.kind !== "ok") {
      if (load.kind === "error") {
        console.error(
          "[WorkspaceViewer] Failed to load a file",
          { loadKind: load.kind },
        );
      }
      this.loadedText = null;
      // Not a file to edit or preview: no Editor label, no mode toggle.
      this.showModeToggle(false, "missing");
      showLoadFailure(
        {
          monacoContainer: this.monacoContainer,
          mediaContainer: this.mediaContainer,
          previewContainer: this.previewContainer,
        },
        filePath,
        load,
      );
      return false;
    }
    const content = load.content;
    this.loadedText = { path: filePath, content };

    this.mediaContainer.style.display = "none";
    if (this.previewContainer) this.previewContainer.style.display = "none";
    this.monacoContainer.style.display = "block";
    this.monacoContainer.style.width = "100%";

    const ext = filePath.substring(filePath.lastIndexOf(".")).toLowerCase();
    const filename = filePath.split("/").pop()?.toLowerCase() ?? "";
    const language =
      LANGUAGE_MAP[ext] ??
      FILENAME_LANGUAGE_MAP[filename] ??
      detectShebang(content) ??
      "plaintext";

    const monaco = (window as any).monaco;
    const monacoReady = !!monaco || (await this.tryLazyLoadMonaco());
    if (seq !== this.loadSeq) return false;
    if (monacoReady) {
      const why = this.whyReadOnly(load.encoding);
      await this.loadIntoMonaco(content, language, why);
      const file = { path: filePath, projectId: this.projectId, text: content };
      this.draft.open(this.monacoEditor, why ? null : file);
    } else {
      this.showFallbackPre(content);
    }
    noteEncoding(this.monacoContainer, load.encoding);
    return true;
  }

  /** Why this text can only be read; "" when it can be edited. */
  private whyReadOnly(encoding: string | null): string {
    if (!this.canEdit)
      return word("You can read this project, but not change it.");
    if (encoding === "UTF-8") return "";
    return word(
      "This file is not UTF-8 text. Editing it here would damage it: download it, or replace it.",
    );
  }

  /** What can be done with a file that is no text (_BinaryBar.ts). */
  private barFor(filePath: string): HTMLElement | null {
    // A table or a diagram is text: its toggle leads to the editor.
    if (!this.projectId || isPreviewable(filePath)) return null;
    return binaryBar({
      path: filePath,
      ...this.project,
      downloadUrl: this.getFileUrl(filePath, true, true),
      canEdit: this.canEdit,
      replaced: () => void this.openFile(filePath),
    });
  }

  private async showMediaFile(filePath: string): Promise<void> {
    // A media file supersedes any text load still in flight.
    ++this.loadSeq;
    this.monacoContainer.style.display = "none";
    if (this.previewContainer) this.previewContainer.style.display = "none";
    this.mediaContainer.style.display = "block";

    const viewer = this.router.getViewer(filePath);
    const bar = this.barFor(filePath);
    if (!viewer) {
      const name = filePath.split("/").pop() ?? filePath;
      this.mediaContainer.replaceChildren(
        ...(bar ? [bar] : []),
        createViewerPlaceholder(`${word("No preview:")} `, name, true),
      );
      return;
    }
    // Each drawing gets a box of its own: one that a later drawing superseded
    // (the file was opened again, or changed on disk) only writes into a box
    // that is no longer on the page, neither its result nor its error.
    const box = document.createElement("div");
    box.style.height = "100%";
    this.mediaContainer.replaceChildren(...(bar ? [bar] : []), box);
    if (bar) box.style.height = `calc(100% - ${bar.offsetHeight}px)`;
    try {
      await viewer.render(box, filePath, this.projectId);
    } catch (err) {
      console.error("[WorkspaceViewer] Viewer render error:", err);
      box.replaceChildren(
        createViewerPlaceholder(
          "Error rendering file: ",
          err instanceof Error ? err.message : String(err),
        ),
      );
    }
  }

  // --- View mode toggle ---

  private switchMode(): void {
    this.setViewMode(this.viewMode === "edit" ? "preview" : "edit");
  }

  private initModeToggle(): void {
    if (!this.modeToggle) return;
    this.updateToggleIcon();

    const isTitle = this.modeToggle.classList.contains(
      "ws-viewer-mode-toggle-title",
    );

    if (isTitle) {
      // Delay single-click to distinguish from double-click
      let clickTimer: ReturnType<typeof setTimeout> | null = null;

      this.modeToggle.addEventListener("click", () => {
        if (clickTimer) clearTimeout(clickTimer);
        clickTimer = setTimeout(() => {
          this.switchMode();
          clickTimer = null;
        }, 250);
      });

      this.modeToggle.addEventListener("dblclick", () => {
        if (clickTimer) {
          clearTimeout(clickTimer);
          clickTimer = null;
        }
        const toggleBtn = document.getElementById("ws-viewer-toggle");
        toggleBtn?.click();
      });
    } else {
      this.modeToggle.addEventListener("click", () => this.switchMode());
    }
  }

  private setViewMode(mode: ViewMode): void {
    this.viewMode = mode;
    const active = this.tabManager.getActiveTab();
    writeStorage(
      active && isMarkdown(active) ? MD_MODE_KEY : "ws-viewer-mode",
      mode,
    );
    this.updateToggleIcon();
    if (active && isPreviewable(active)) {
      this.applyViewMode(active);
    }
  }

  private updateToggleIcon(): void {
    if (!this.modeToggle) return;
    const isEdit = this.viewMode === "edit";
    const active = this.tabManager?.getActiveTab();
    if (active && isMarkdown(active)) {
      this.modeToggle.dataset.markdownMode = isEdit ? "raw" : "rendered";
      showLabel(this.modeToggle, markdownLabel(isEdit, this.canEdit));
      return;
    }
    showLabel(this.modeToggle, toggleLabel(isEdit));
  }

  private showModeToggle(show: boolean, fileType?: string): void {
    if (!this.modeToggle) return;
    if (this.modeToggle.classList.contains("ws-viewer-mode-toggle-title")) {
      if (show) {
        // Previewable file: restore toggle clickability
        this.modeToggle.style.cursor = "";
        this.updateToggleIcon();
      } else {
        // Non-toggleable file: show current mode label (not toggle action)
        const isEditor = fileType === "text" && this.canEdit;
        this.viewMode = isEditor ? "edit" : "preview";
        this.modeToggle.style.cursor = "default";
        showLabel(this.modeToggle, plainLabel(isEditor));
      }
    } else {
      this.modeToggle.style.display = show ? "inline-flex" : "none";
    }
  }

  private async applyViewMode(filePath?: string): Promise<void> {
    const active = filePath || this.tabManager.getActiveTab() || "";
    const isMd = active.endsWith(".md");
    const hasPreview = !!this.previewContainer && !!this.previewPanel;

    if (this.viewMode === "edit") {
      this.mediaContainer.style.display = "none";
      if (this.previewContainer) this.previewContainer.style.display = "none";
      this.monacoContainer.style.display = "block";
      this.monacoContainer.style.width = "100%";
      // For non-md previewable types, load source into Monaco
      if (!isMd && active && !this.draft.changed) {
        await this.showTextFile(active);
      }
    } else {
      this.monacoContainer.style.display = "none";
      if (isMd && hasPreview) {
        // Markdown: use dedicated preview panel (sanitised render)
        this.mediaContainer.style.display = "none";
        this.previewContainer!.style.display = "block";
        this.previewContainer!.style.width = "100%";
        const text =
          this.draft.textOf(active) ??
          (this.loadedText?.path === active
            ? this.loadedText.content
            : this.monacoEditor?.getValue());
        if (typeof text === "string") this.previewPanel!.render(text);
      } else if (active) {
        // Non-md previewable: render via media viewer (mermaid, graphviz, csv)
        if (this.previewContainer) this.previewContainer.style.display = "none";
        await this.showMediaFile(active);
      }
    }
    if (this.monacoEditor && this.monacoContainer.style.display !== "none") {
      this.monacoEditor.layout();
    }
  }

  // --- Monaco helpers ---

  private async loadIntoMonaco(
    content: string,
    language: string,
    whyReadOnly: string,
  ): Promise<void> {
    const monaco = (window as any).monaco;
    if (!monaco) return;
    const reading = {
      readOnly: whyReadOnly !== "",
      readOnlyMessage: { value: whyReadOnly },
    };
    if (!this.monacoEditor) {
      this.monacoEditor = monaco.editor.create(this.monacoContainer, {
        value: content,
        language,
        automaticLayout: true,
        theme: this.resolveMonacoTheme(),
        fontSize: this.getSavedFontSize(),
        fontFamily: "'JetBrains Mono', 'Monaco', 'Menlo', monospace",
        minimap: { enabled: true },
        scrollBeyondLastLine: false,
        wordWrap: "on",
        ...reading,
      });
    } else {
      const model = this.monacoEditor.getModel();
      if (model) monaco.editor.setModelLanguage(model, language);
      // The same text again (just saved here): the cursor stays where it is.
      if (this.monacoEditor.getValue() !== content)
        this.monacoEditor.setValue(content);
      this.monacoEditor.updateOptions(reading);
    }
  }

  /** Get saved font size from context-zoom system, or default 14px. */
  private getSavedFontSize(): number {
    const saved = localStorage.getItem("scitex-viewer-font-zoom");
    if (saved) return Math.round(parseFloat(saved) * 14);
    return 14;
  }

  private resolveMonacoTheme(): string {
    const saved = localStorage.getItem("monaco-editor-theme");
    if (saved) return saved;
    return document.documentElement.getAttribute("data-theme") === "dark"
      ? "vs-dark"
      : "vs";
  }

  private async tryLazyLoadMonaco(): Promise<boolean> {
    return loadMonaco();
  }

  private showFallbackPre(content: string): void {
    this.monacoContainer.innerHTML = "";
    const pre = document.createElement("pre");
    pre.className = "ws-viewer-fallback-pre";
    pre.textContent = content;
    this.monacoContainer.appendChild(pre);
  }
}

// Named re-exports so consumers can import from this entry point.
export { detectFileType } from "./types";
export type { FileType, TabInfo, Viewer } from "./types";
