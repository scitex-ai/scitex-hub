/**
 * Workspace Sidebar — pane switching, collapse/expand, mobile drawer.
 *
 * Manages the Claude.ai-inspired single-pane layout:
 * - Core panes (chat, console, files, editor) switch client-side
 * - Module panes navigate via URL (Django routing)
 * - Sidebar expand/collapse persisted in localStorage
 * - Mobile drawer with backdrop + swipe-to-close
 */

import { initAjaxLinks, loadPageContent } from "./ajax-loader";
import { initSidebarContextMenu } from "./context-menu";
import { handleSidebarKeyDown } from "./keyboard";

const STORAGE_KEY_SIDEBAR = "ws-sidebar-state";
const STORAGE_KEY_PANE = "ws-active-pane";

export function safeSameOriginNavigationUrl(raw: string): string | null {
  try {
    const url = new URL(raw, window.location.href);
    return url.origin === window.location.origin &&
      /^https?:$/.test(url.protocol)
      ? url.href
      : null;
  } catch {
    return null;
  }
}

function isSafeModuleName(value: string): boolean {
  return /^[a-z][a-z0-9_]{0,63}$/.test(value);
}

type PaneId = "chat" | "console" | "files" | "editor" | "module";

class WorkspaceSidebar {
  private sidebar: HTMLElement | null = null;
  private sidebarInner: HTMLElement | null = null;
  private backdrop: HTMLElement | null = null;
  private toggleBtn: HTMLElement | null = null;
  private hamburger: HTMLElement | null = null;
  private items: NodeListOf<HTMLElement> | null = null;
  private panes: NodeListOf<HTMLElement> | null = null;
  private currentPane: PaneId = "chat";
  private touchStartX = 0;

  init(): void {
    this.sidebar = document.getElementById("workspace-sidebar");
    if (!this.sidebar) return;

    this.sidebarInner = document.getElementById("sidebar-inner");
    this.backdrop = document.getElementById("sidebar-backdrop");
    this.toggleBtn = document.getElementById("sidebar-toggle");
    this.hamburger = document.getElementById("mobile-hamburger");
    this.items = this.sidebar.querySelectorAll<HTMLElement>(".sidebar-item");
    this.panes = document.querySelectorAll<HTMLElement>(".workspace-pane");

    this.restoreState();
    this.bindEvents();
    this.activateInitialPane();
  }

  /* ── State persistence ──────────────────────────────────── */

  private restoreState(): void {
    if (!this.sidebar) return;

    // On mobile (viewport <= 767px), always start collapsed to avoid
    // the sidebar overlay covering content on page load.
    const isMobile = window.matchMedia("(max-width: 767px)").matches;
    if (isMobile) {
      this.sidebar.setAttribute("data-sidebar-state", "collapsed");
      return;
    }

    // Desktop/tablet: restore saved preference, default to expanded
    const saved = localStorage.getItem(STORAGE_KEY_SIDEBAR);
    this.sidebar.setAttribute(
      "data-sidebar-state",
      saved === "collapsed" ? "collapsed" : "expanded",
    );
  }

  private activateInitialPane(): void {
    // Check data-initial-pane (set by /chat/, /console/, /files/ routes)
    const initialPane = document.body.getAttribute("data-initial-pane");
    if (initialPane && this.isCorePaneId(initialPane)) {
      this.switchPane(initialPane as PaneId, false);
      return;
    }

    // Check URL hash (#chat, #console, #files)
    const hash = window.location.hash.replace("#", "");
    if (hash && this.isCorePaneId(hash)) {
      this.switchPane(hash as PaneId, false);
      return;
    }

    // If we're on a module page, activate "module" pane
    // Detect module from URL path as primary source (more reliable)
    const path = window.location.pathname;
    const urlModule = path.match(/^\/apps\/([^/]+)\//)?.[1] || null;
    const trackModule =
      urlModule || document.body.getAttribute("data-track-module");

    if (trackModule === "my_projects" && path === "/") {
      // Root "/" renders the Hub (Gitea-style dashboard) in the module pane.
      // Activate it so the hub content is visible instead of falling through
      // to the last-used core pane (which would hide the hub content).
      this.switchPane("module", false);
      // Clear all sidebar-item highlights — the logo link is the "Home" affordance
      this.items?.forEach((i) => i.classList.remove("active"));
    } else if (urlModule || (trackModule && trackModule !== "files")) {
      // "files" alone is the root /files/ editor pane; /apps/files/ is the Files app.
      this.switchPane("module", false);
      this.highlightModuleItem(trackModule);
    } else if (path.startsWith("/ai-setup/")) {
      this.switchPane("module", false);
      this.highlightActionBtn("sidebar-ai-setup");
    } else if (path.startsWith("/search/")) {
      this.switchPane("module", false);
    } else {
      const saved = localStorage.getItem(STORAGE_KEY_PANE) as PaneId | null;
      this.switchPane(
        saved && this.isCorePaneId(saved) ? saved : "chat",
        false,
      );
    }
  }

  private isCorePaneId(id: string): id is PaneId {
    return ["chat", "console", "editor", "module"].includes(id);
  }

  /* ── Event binding ──────────────────────────────────────── */

  private bindEvents(): void {
    // Sidebar item clicks
    this.items?.forEach((item) => {
      item.addEventListener("click", (e) => this.onItemClick(e, item));
    });

    // Toggle expand/collapse
    this.toggleBtn?.addEventListener("click", () => this.toggleSidebar());

    // Mobile hamburger
    this.hamburger?.addEventListener("click", () => this.openDrawer());

    // Backdrop click closes sidebar
    this.backdrop?.addEventListener("click", () => this.closeDrawer());

    // Swipe to close sidebar
    this.sidebarInner?.addEventListener("touchstart", (e) => {
      this.touchStartX = e.touches[0].clientX;
    });
    this.sidebarInner?.addEventListener("touchend", (e) => {
      const dx = e.changedTouches[0].clientX - this.touchStartX;
      if (dx < -60) this.closeDrawer();
    });

    // Keyboard shortcuts (Alt+key)
    document.addEventListener("keydown", (e) =>
      handleSidebarKeyDown(e, (p, h) => this.switchPane(p, h)),
    );

    // Path-based pane switches do not fire hashchange.
    let chatDraft: HTMLTextAreaElement | null = null;
    window.addEventListener("popstate", (event) => {
      const pane = event.state?.pane;
      if (!this.isCorePaneId(pane) || pane === this.currentPane) return;
      if (!Array.from(this.panes ?? []).some((el) => el.dataset.pane === pane)) return;
      const active = document.activeElement;
      if (this.currentPane === "chat") {
        chatDraft = active instanceof HTMLTextAreaElement &&
          active.closest('.workspace-pane[data-pane="chat"]') ? active : null;
        chatDraft?.blur();
      }
      this.switchPane(pane, false);
      // Restore the previous caret before the first keystroke on Forward.
      if (pane === "chat" && chatDraft?.isConnected &&
          !document.body.classList.contains("search-modal-open")) {
        chatDraft.focus({ preventScroll: true });
      }
    });

    // Hash change (browser back/forward)
    window.addEventListener("hashchange", () => {
      const hash = window.location.hash.replace("#", "");
      if (hash && this.isCorePaneId(hash) && hash !== this.currentPane) {
        this.switchPane(hash as PaneId, false);
      }
    });

    // New chat button
    document
      .getElementById("sidebar-new-chat")
      ?.addEventListener("click", () => {
        this.switchPane("chat", true);
        const newChatBtn = document.querySelector<HTMLElement>(
          ".stx-shell-ai-new-chat",
        );
        newChatBtn?.click();
      });

    // Search button — load search page via AJAX
    document.getElementById("sidebar-search")?.addEventListener("click", () => {
      this.switchPane("module", true);
      this.items?.forEach((i) => i.classList.remove("active"));
      loadPageContent("/search/");
      this.closeDrawer();
    });

    // AI Setup button — load AI Setup hub into module pane
    document
      .getElementById("sidebar-ai-setup")
      ?.addEventListener("click", (e) => {
        e.preventDefault();
        this.switchPane("module", true);
        this.items?.forEach((i) => i.classList.remove("active"));
        this.highlightActionBtn("sidebar-ai-setup");
        loadPageContent("/ai-setup/");
        this.closeDrawer();
      });

    // Project selector dropdown toggle
    this.initProjectDropdown();

    // AJAX page loading for [data-ajax-load] links
    initAjaxLinks();

    // Right-click context menu on module items
    initSidebarContextMenu();
  }

  private initProjectDropdown(): void {
    const toggle = document.getElementById("sidebar-project-toggle");
    const dropdown = document.getElementById("sidebar-project-dropdown");
    const filterInput = document.getElementById(
      "sidebar-project-filter-input",
    ) as HTMLInputElement | null;
    if (!toggle || !dropdown) return;

    toggle.addEventListener("click", (e) => {
      e.stopPropagation();
      const isOpen = dropdown.classList.toggle("open");
      if (isOpen && filterInput) {
        filterInput.value = "";
        this.filterProjects("");
        setTimeout(() => filterInput.focus(), 50);
      }
    });

    // Close on outside click
    document.addEventListener("click", () => {
      dropdown.classList.remove("open");
    });

    dropdown.addEventListener("click", (e) => {
      e.stopPropagation();
    });

    // Fuzzy filter
    filterInput?.addEventListener("input", () => {
      this.filterProjects(filterInput.value);
    });
  }

  private filterProjects(query: string): void {
    const items = document.querySelectorAll<HTMLElement>(
      ".sidebar-project-item",
    );
    const q = query.toLowerCase().trim();

    items.forEach((item) => {
      if (!q) {
        item.classList.remove("hidden");
        return;
      }
      const searchText = (
        item.getAttribute("data-project-search") ||
        item.textContent ||
        ""
      ).toLowerCase();
      // Fuzzy match: all query chars appear in order in search text
      let qi = 0;
      for (let si = 0; si < searchText.length && qi < q.length; si++) {
        if (searchText[si] === q[qi]) qi++;
      }
      item.classList.toggle("hidden", qi < q.length);
    });
  }

  /* ── Pane switching ─────────────────────────────────────── */

  private onItemClick(e: Event, item: HTMLElement): void {
    const paneId = item.getAttribute("data-pane") as PaneId | null;
    if (!paneId) return;

    const moduleName = item.getAttribute("data-module");

    if (paneId === "module" && moduleName) {
      // Module items: switch to module pane + load content via AJAX
      e.preventDefault();
      this.switchPane("module", true);
      this.highlightModuleItem(moduleName);
      this.clearActionBtnHighlight();
      this.loadModuleContent(moduleName, item);
      this.closeDrawer();
      return;
    }

    // Core panes: prevent default and switch client-side
    e.preventDefault();
    this.clearActionBtnHighlight();
    this.switchPane(paneId, true);
    this.closeDrawer();
  }

  private switchPane(paneId: PaneId, persist: boolean): void {
    if (!this.panes) return;

    const previousPane = this.currentPane;
    this.currentPane = paneId;

    // Hide all panes, show selected
    this.panes.forEach((pane) => {
      const id = pane.getAttribute("data-pane");
      pane.classList.toggle("active", id === paneId);
    });

    // Move AI panel to the active Chat/Console pane
    if (paneId === "chat" || paneId === "console") {
      this.moveAiPanel(paneId);
      this.switchAiPanelMode(paneId === "chat" ? "chat" : "console");
    }

    // Force-uncollapse any inner panels (clear old localStorage collapsed state)
    this.forceExpandPanels(paneId);

    // Update sidebar active state for core panes
    this.items?.forEach((item) => {
      const itemPane = item.getAttribute("data-pane");
      const itemModule = item.getAttribute("data-module");

      if (paneId !== "module") {
        item.classList.toggle("active", itemPane === paneId && !itemModule);
      }
    });

    if (persist && paneId !== "module") {
      localStorage.setItem(STORAGE_KEY_PANE, paneId);
      const paneUrls: Record<string, string> = {
        chat: "/chat/",
        console: "/console/",
        editor: "/files/",
      };
      const targetUrl = paneUrls[paneId] || `/#${paneId}`;
      // Mode changes can replace the current entry. Preserve its navigation
      // metadata and remember which pane Back should reveal.
      history.replaceState({ ...history.state, pane: previousPane }, "");
      history.pushState({ pane: paneId }, "", targetUrl);
    }

    document.dispatchEvent(
      new CustomEvent("workspace-pane-changed", { detail: { pane: paneId } }),
    );
  }

  private highlightActionBtn(btnId: string): void {
    this.sidebar
      ?.querySelectorAll<HTMLElement>(".sidebar-action-btn")
      .forEach((btn) => btn.classList.remove("active"));
    document.getElementById(btnId)?.classList.add("active");
  }

  private clearActionBtnHighlight(): void {
    this.sidebar
      ?.querySelectorAll<HTMLElement>(".sidebar-action-btn")
      .forEach((btn) => btn.classList.remove("active"));
  }

  private highlightModuleItem(moduleName: string): void {
    this.items?.forEach((item) => {
      const itemModule = item.getAttribute("data-module");
      if (itemModule) {
        item.classList.toggle("active", itemModule === moduleName);
      } else if (item.getAttribute("data-pane") !== "module") {
        item.classList.remove("active");
      }
    });
  }

  /* ── AJAX module loading ─────────────────────────────────── */

  private async loadModuleContent(
    moduleName: string,
    item: HTMLElement,
  ): Promise<void> {
    const pane = document.getElementById("main-content");
    if (!pane) return;
    if (!isSafeModuleName(moduleName)) {
      console.error("[sidebar] Refused invalid module identifier");
      return;
    }

    // If already showing this module, skip
    const current = pane.getAttribute("data-app-accent");
    if (current === moduleName && !pane.classList.contains("switching")) {
      return;
    }

    pane.classList.add("switching");

    try {
      const resp = await fetch(
        `/apps/workspace/content/${encodeURIComponent(moduleName)}/`,
        {
          headers: { "X-Workspace-Shell": "1" },
          credentials: "same-origin",
        },
      );

      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);

      const html = await resp.text();
      pane.innerHTML = html;

      // Re-execute inline scripts
      pane.querySelectorAll("script").forEach((old) => {
        if (old.type === "importmap") {
          old.remove();
          return;
        }
        const replacement = document.createElement("script");
        Array.from(old.attributes).forEach((attr) =>
          replacement.setAttribute(attr.name, attr.value),
        );
        replacement.textContent = old.textContent;
        old.replaceWith(replacement);
      });

      // Update accent and URL
      pane.setAttribute("data-app-accent", moduleName);
      pane.style.removeProperty("--app-accent-color");
      const href = item.getAttribute("href") || `/apps/${moduleName}/`;
      const safeHref = safeSameOriginNavigationUrl(href);
      history.pushState(
        { module: moduleName },
        "",
        safeHref ?? `/apps/${encodeURIComponent(moduleName)}/`,
      );

      document.dispatchEvent(
        new CustomEvent("workspace:module-injected", {
          detail: { module: moduleName },
        }),
      );
    } catch (err) {
      console.error("[sidebar] Failed to load module:", moduleName, err);
      // Fallback: navigate normally
      const href = item.getAttribute("href") || `/apps/${moduleName}/`;
      const safeHref = safeSameOriginNavigationUrl(href);
      if (safeHref) location.assign(safeHref);
    } finally {
      pane.classList.remove("switching");
    }
  }

  /* ── Force expand inner panels ───────────────────────────── */

  private forceExpandPanels(paneId: string): void {
    const pane = document.getElementById(`pane-${paneId}`);
    if (!pane) return;

    // Remove collapsed class from all inner sidebars
    pane.querySelectorAll<HTMLElement>(".stx-shell-sidebar").forEach((el) => {
      el.classList.remove("collapsed");
      el.removeAttribute("aria-hidden");
    });
  }

  /* ── AI panel DOM movement ───────────────────────────────── */

  private moveAiPanel(targetPane: "chat" | "console"): void {
    const aiContainer = document.getElementById("ai-panel-container");
    const targetEl = document.getElementById(`pane-${targetPane}`);
    if (!aiContainer || !targetEl) return;

    // Move the AI panel into the target pane
    targetEl.appendChild(aiContainer);
  }

  /* ── AI panel mode switching ──────────────────────────────── */

  private switchAiPanelMode(mode: "chat" | "console"): void {
    // Click the mode toggle button in the AI panel
    const modeBtn = document.querySelector<HTMLElement>(
      `.stx-shell-ai-mode-btn[data-mode="${mode}"]`,
    );
    if (modeBtn && !modeBtn.classList.contains("active")) {
      modeBtn.click();
    }
  }

  /* ── Sidebar toggle ─────────────────────────────────────── */

  private toggleSidebar(): void {
    if (!this.sidebar) return;

    // M3/M4 fix: On mobile, use the drawer pattern (open/close)
    // instead of just toggling the data attribute, because the CSS
    // now requires .drawer-open class to show the expanded sidebar.
    const isMobile = window.matchMedia("(max-width: 767px)").matches;
    if (isMobile) {
      if (this.sidebar.classList.contains("drawer-open")) {
        this.closeDrawer();
      } else {
        this.openDrawer();
      }
      return;
    }

    const current = this.sidebar.getAttribute("data-sidebar-state");
    const next = current === "collapsed" ? "expanded" : "collapsed";
    this.sidebar.setAttribute("data-sidebar-state", next);
    localStorage.setItem(STORAGE_KEY_SIDEBAR, next);
  }

  /* ── Mobile drawer ──────────────────────────────────────── */

  private openDrawer(): void {
    this.sidebar?.classList.add("drawer-open");
    document.body.style.overflow = "hidden";
  }

  private closeDrawer(): void {
    if (!this.sidebar) return;
    this.sidebar.setAttribute("data-sidebar-state", "collapsed");
    localStorage.setItem(STORAGE_KEY_SIDEBAR, "collapsed");
    this.sidebar.classList.remove("drawer-open");
    document.body.style.overflow = "";
  }
}

// Auto-init on DOM ready
const sidebar = new WorkspaceSidebar();
if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => sidebar.init());
} else {
  sidebar.init();
}

export { WorkspaceSidebar };
