/**
 * Agent panel — the one place for the agent on every page. The dock's Chat
 * button and the edge launcher open it over the current page instead of
 * navigating to /chat/.
 *
 * Wide screens: a side panel that narrows the page (never covers it), on the
 * edge its `data-side` names (left by default) and resized by the edge that
 * faces the page. Narrow screens: a bottom sheet with two heights, closed on
 * every page until the person opens it. Collapse keeps the conversation frame;
 * Close discards it. Geometry and the remembered state live in
 * agent-panel-state.ts.
 */

import {
  DEFAULT_WIDTH,
  PANEL_STATE_KEY,
  type PanelMode,
  type PanelState,
  type SheetHeight,
  clampWidth,
  keyResizeDelta,
  panelMode,
  panelSide,
  projectLabel,
  opensOnFirstVisit,
  parseState,
  sheetAfterDrag,
  sheetHeight,
  widthFromPointer,
} from "./agent-panel-state";
import {
  CHAT_URL,
  EMBED_SENT_MESSAGE,
  EMBED_THEME_MESSAGE,
  effectiveTheme,
  embedUrl,
  fullProjectName,
} from "./chat-float";
import { isAppPagePath, trustedParentNavigationPath } from "./embed-navigation";
import { bindFocusShortcut } from "./agent-panel-keys";

const SIDE_CLASS = "stx-agent-side";
const SHEET_CLASS = "stx-agent-sheet";
const TALL_CLASS = "stx-agent-sheet-tall";
const WIDTH_VAR = "--stx-agent-panel-width";
const HEIGHT_VAR = "--stx-agent-sheet-height";
/** Mirrors the panel's side on <html>, where the page makes room for it. */
const SIDE_ATTR = "data-agent-side";

export interface ChatPanelOptions {
  navigate?: (path: string) => void;
}

function readState(signedIn = false): PanelState {
  try {
    const raw = window.localStorage.getItem(PANEL_STATE_KEY);
    const state = parseState(raw);
    if (opensOnFirstVisit(raw, signedIn)) state.open = true;
    return state;
  } catch {
    // Storage unavailable: a close could not be kept, so it never opens itself.
    return parseState(null);
  }
}

function writeState(state: PanelState): void {
  try {
    window.localStorage.setItem(PANEL_STATE_KEY, JSON.stringify(state));
  } catch {
    /* storage unavailable: the panel just forgets */
  }
}

/** True for the embedded chat's own "the user sent a message" notice. */
export function isSentFromFrame(
  event: MessageEvent,
  frameWindow: Window | null,
  origin: string,
): boolean {
  return (
    event.origin === origin &&
    frameWindow !== null &&
    event.source === frameWindow &&
    (event.data as { type?: unknown } | null)?.type === EMBED_SENT_MESSAGE
  );
}

export function initChatPanel(
  dock: HTMLElement,
  options: ChatPanelOptions = {},
): void {
  const navigate =
    options.navigate ?? ((path: string) => window.location.assign(path));
  const toggle = dock.querySelector<HTMLElement>("[data-dock-chat-toggle]");
  const panel = document.querySelector<HTMLElement>("[data-dock-chat-panel]");
  const frame = panel?.querySelector<HTMLIFrameElement>(
    "[data-dock-chat-frame]",
  );
  if (!toggle || !panel || !frame) return;
  // On the full chat page itself the button keeps navigating (it is active).
  if (window.location.pathname.startsWith(CHAT_URL)) return;
  if (panel.parentElement !== document.body) document.body.appendChild(panel);

  const root = document.documentElement;
  const launcher = document.querySelector<HTMLElement>(
    "[data-dock-chat-launcher]",
  );
  if (launcher && launcher.parentElement !== document.body) {
    document.body.appendChild(launcher);
  }
  const title = panel.querySelector<HTMLElement>("[data-dock-chat-title]");
  const head = panel.querySelector<HTMLElement>("[data-dock-chat-head]");
  const resizer = panel.querySelector<HTMLElement>("[data-dock-chat-resize]");
  const maxBtn = panel.querySelector<HTMLElement>("[data-dock-chat-maximize]");
  const minBtn = panel.querySelector<HTMLElement>("[data-dock-chat-minimize]");

  // The one place that decides the side: the panel's data-side (default left).
  // The launcher and <html> mirror it so the CSS for each follows it.
  const edge = panelSide(panel.dataset.side);
  panel.dataset.side = edge;
  if (launcher) launcher.dataset.side = edge;
  root.setAttribute(SIDE_ATTR, edge);

  const state = readState(panel.dataset.firstOpen !== undefined);
  let mode: PanelMode = panelMode(window.innerWidth);
  let isOpen = state.open && mode === "side";

  const darkQuery = window.matchMedia?.("(prefers-color-scheme: dark)");
  const pageTheme = () =>
    effectiveTheme(
      root.getAttribute("data-theme"),
      darkQuery?.matches ?? false,
    );
  const syncTheme = () => {
    if (!frame.isConnected) return;
    frame.contentWindow?.postMessage(
      { type: EMBED_THEME_MESSAGE, theme: pageTheme() },
      window.location.origin,
    );
  };
  const loading = panel.querySelector<HTMLElement>("[data-dock-chat-loading]");
  const showLoading = (shown: boolean) => {
    if (loading) loading.hidden = !shown;
    // The conversation being left takes no more input: it may be another project's.
    frame.inert = shown;
    frame.style.visibility = shown ? "hidden" : "";
  };
  frame.addEventListener("load", () => {
    if (frame.getAttribute("src")) showLoading(false);
  });
  frame.addEventListener("load", syncTheme);
  new MutationObserver(syncTheme).observe(root, {
    attributes: true,
    attributeFilter: ["data-theme"],
  });
  darkQuery?.addEventListener?.("change", syncTheme);

  const resetFrame = () => {
    frame.removeAttribute("src");
    showLoading(false);
  };

  const activeProject = () =>
    fullProjectName(
      new URLSearchParams(window.location.search).get("project"),
      // An app's own document says nothing about its project; the dock does.
      { ...document.getElementById("site-dock")?.dataset, ...document.body.dataset },
    );

  /** True when the kept frame no longer shows Chat for the page under it. */
  const frameIsStale = (): boolean => {
    const src = frame.getAttribute("src");
    if (!src) return true;
    try {
      const kept = new URL(src, window.location.origin);
      if (kept.pathname !== CHAT_URL) return true;
      if (kept.searchParams.get("project") !== (activeProject() ?? null))
        return true;
      if (
        kept.searchParams.get("ctx_path") !==
        window.location.pathname.slice(0, 200)
      ) {
        return true;
      }
      const live = frame.contentWindow?.location;
      return Boolean(
        live && live.href !== "about:blank" && live.pathname !== CHAT_URL,
      );
    } catch {
      return true;
    }
  };

  const render = () => {
    mode = panelMode(window.innerWidth);
    const side = isOpen && mode === "side";
    const sheet = isOpen && mode === "sheet";
    panel.hidden = !isOpen;
    panel.dataset.mode = mode;
    panel.dataset.sheet = state.sheet;
    if (launcher) launcher.hidden = isOpen;
    toggle.setAttribute("aria-expanded", String(isOpen));
    toggle.classList.toggle("is-active", isOpen);
    root.classList.toggle(SIDE_CLASS, side);
    root.classList.toggle(SHEET_CLASS, sheet);
    root.classList.toggle(TALL_CLASS, sheet && state.sheet === "tall");
    if (side) {
      const width = clampWidth(state.width, window.innerWidth);
      root.style.setProperty(WIDTH_VAR, `${width}px`);
      resizer?.setAttribute("aria-valuenow", String(width));
    } else {
      root.style.removeProperty(WIDTH_VAR);
    }
    if (sheet) {
      const height = sheetHeight(state.sheet, window.innerHeight);
      root.style.setProperty(HEIGHT_VAR, `${height}px`);
    } else {
      root.style.removeProperty(HEIGHT_VAR);
    }
    if (minBtn) {
      const sideLabel =
        edge === "left"
          ? minBtn.dataset.labelSideLeft
          : minBtn.dataset.labelSideRight;
      const label =
        (mode === "side" ? sideLabel : minBtn.dataset.labelSheet) ?? "";
      if (label) {
        minBtn.setAttribute("aria-label", label);
        minBtn.setAttribute("title", label);
      }
    }
    if (maxBtn) {
      const tall = state.sheet === "tall";
      const label =
        (tall ? maxBtn.dataset.labelRestore : maxBtn.dataset.labelMax) ?? "";
      maxBtn.setAttribute("aria-label", label);
      maxBtn.setAttribute("title", label);
      panel.classList.toggle("is-maximized", tall);
    }
  };

  const setOpen = (open: boolean) => {
    if (open) {
      if (title) {
        // The project, not the page's name: that page is open beside the panel.
        const project = activeProject() ?? "";
        title.textContent = projectLabel(project);
        title.title = project;
      }
      if (frameIsStale()) {
        showLoading(true);
        frame.src = embedUrl(
          window.location.pathname,
          document.title,
          pageTheme(),
          activeProject(),
        );
      }
    }
    isOpen = open;
    if (mode === "side") state.open = open;
    writeState(state);
    render();
  };

  /** Close: collapse and discard the conversation frame. */
  const close = () => {
    setOpen(false);
    resetFrame();
  };

  const setSheet = (sheet: SheetHeight) => {
    state.sheet = sheet;
    writeState(state);
    render();
  };

  // A message sent from the phone sheet: grow it so the answer is in view.
  window.addEventListener("message", (event) => {
    if (!isSentFromFrame(event, frame.contentWindow, window.location.origin)) {
      return;
    }
    if (isOpen && mode === "sheet" && state.sheet !== "tall") {
      setSheet("tall");
    }
  });

  let navigationPending = false;
  window.addEventListener("message", (event) => {
    if (navigationPending) return;
    const target = trustedParentNavigationPath(
      event,
      frame.contentWindow,
      window.location.origin,
    );
    if (!target) return;
    navigationPending = true;
    // An app page the assistant opened ("open it in Live Paper"): the panel
    // stays open beside it. Settings pages close the panel first.
    if (!isAppPagePath(target)) close();
    navigate(target);
  });
  // A top-level Back or a Settings Cancel may restore this page from bfcache.
  // Release the click guard and discard any stale nested iframe document.
  window.addEventListener("pageshow", () => {
    navigationPending = false;
    if (panel.hidden) resetFrame();
  });

  // The project can change without a page load (My Projects; the header while a
  // terminal is open). A panel left on the old project would send questions, and
  // changes, there. A project named by the page's own address stays.
  window.addEventListener("scitex:project-switched", (event) => {
    if (!panel.isConnected) return;
    if (new URLSearchParams(window.location.search).get("project")) return;
    const { ownerUsername, projectSlug, projectId } =
      (event as CustomEvent).detail ?? {};
    if (!ownerUsername || !projectSlug) return;
    document.body.dataset.activeProjectKey = `${ownerUsername}/${projectSlug}`;
    document.body.dataset.activeProjectId = String(projectId ?? "");
    const named = document.querySelector<HTMLElement>("[data-chat-scope] span");
    if (named) named.textContent = `${ownerUsername}/${projectSlug}`;
    if (isOpen) setOpen(true);
    else if (frame.hasAttribute("src") && frameIsStale()) resetFrame();
  });

  toggle.addEventListener("click", (e) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
    e.preventDefault();
    setOpen(panel.hidden);
  });
  launcher?.addEventListener("click", () => setOpen(true));
  minBtn?.addEventListener("click", () => setOpen(false));
  maxBtn?.addEventListener("click", () =>
    setSheet(state.sheet === "tall" ? "peek" : "tall"),
  );
  panel
    .querySelector("[data-dock-chat-close]")
    ?.addEventListener("click", close);
  panel.addEventListener("keydown", (e) => {
    if (e.key === "Escape") setOpen(false);
  });
  bindFocusShortcut({
    frame,
    isOpen: () => isOpen,
    open: () => setOpen(true),
    collapse: () => setOpen(false),
  });

  /* ── Side panel: drag the edge that faces the page ──────── */

  const setWidth = (width: number, persist: boolean) => {
    state.width = clampWidth(width, window.innerWidth);
    if (persist) writeState(state);
    render();
  };

  resizer?.addEventListener("pointerdown", (down: PointerEvent) => {
    if (mode !== "side") return;
    if (down.pointerType === "mouse" && down.button !== 0) return;
    down.preventDefault();
    try {
      resizer.setPointerCapture(down.pointerId);
    } catch {
      /* capture is best-effort */
    }
    // The frame would swallow the pointer once it passes over it.
    panel.classList.add("is-resizing");
    const onMove = (e: PointerEvent) => {
      if (e.pointerId !== down.pointerId) return;
      setWidth(widthFromPointer(edge, e.clientX, window.innerWidth), false);
    };
    const onUp = (e: PointerEvent) => {
      if (e.pointerId !== down.pointerId) return;
      resizer.removeEventListener("pointermove", onMove);
      resizer.removeEventListener("pointerup", onUp);
      resizer.removeEventListener("pointercancel", onUp);
      panel.classList.remove("is-resizing");
      writeState(state);
    };
    resizer.addEventListener("pointermove", onMove);
    resizer.addEventListener("pointerup", onUp);
    resizer.addEventListener("pointercancel", onUp);
  });
  resizer?.addEventListener("dblclick", () => setWidth(DEFAULT_WIDTH, true));
  resizer?.addEventListener("keydown", (e: KeyboardEvent) => {
    const delta = keyResizeDelta(edge, e.key);
    if (delta === 0 || mode !== "side") return;
    e.preventDefault();
    setWidth(clampWidth(state.width, window.innerWidth) + delta, true);
  });

  /* ── Bottom sheet: drag the header ──────────────────────── */

  head?.addEventListener("pointerdown", (down: PointerEvent) => {
    if (mode !== "sheet") return;
    if ((down.target as Element | null)?.closest("button")) return;
    if (down.pointerType === "mouse" && down.button !== 0) return;
    const startHeight = sheetHeight(state.sheet, window.innerHeight);
    try {
      head.setPointerCapture(down.pointerId);
    } catch {
      /* capture is best-effort */
    }
    panel.classList.add("is-resizing");
    const onMove = (e: PointerEvent) => {
      if (e.pointerId !== down.pointerId) return;
      const height = Math.max(88, startHeight - (e.clientY - down.clientY));
      root.style.setProperty(HEIGHT_VAR, `${Math.round(height)}px`);
    };
    const onUp = (e: PointerEvent) => {
      if (e.pointerId !== down.pointerId) return;
      head.removeEventListener("pointermove", onMove);
      head.removeEventListener("pointerup", onUp);
      head.removeEventListener("pointercancel", onUp);
      panel.classList.remove("is-resizing");
      const next =
        e.type === "pointercancel"
          ? state.sheet
          : sheetAfterDrag(state.sheet, e.clientY - down.clientY);
      if (next === "collapsed") setOpen(false);
      else setSheet(next);
    };
    head.addEventListener("pointermove", onMove);
    head.addEventListener("pointerup", onUp);
    head.addEventListener("pointercancel", onUp);
  });

  window.addEventListener("resize", render);

  if (isOpen) setOpen(true);
  else render();
}
