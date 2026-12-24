/**
 * Site dock — behaviour for the one dock on every page (operator, 2026-09-14).
 *
 * Markup: templates/global_base_partials/site_dock.html
 * Styles: static/shared/css/components/site-dock.css
 *
 * 1. Anchors the dock to <body>, so no transformed / zoomed ancestor can turn
 *    its position:fixed into "floats mid-screen" (the iOS failure the old
 *    launcher dock hit, operator msgs 608-610).
 * 2. Drag: the grabber moves the dock anywhere in the viewport. The position is
 *    remembered per device in localStorage. Dropping the dock back at the
 *    bottom, or Escape on the grabber, docks it again.
 * 3. Minimize: the dock starts collapsed to a grip pill so it never covers
 *    page content by default; one tap / click on the pill restores it and
 *    one tap on the grip collapses it again. Enter / Space on the grip
 *    toggles. A press that travels TAP_SLOP_PX is a drag and never toggles.
 *    Remembered per device. A press on the page, or following a dock link,
 *    collapses it again (_site-dock/outside-press.ts).
 * 4. Back / Forward: history.back() / history.forward(), enabled from the
 *    in-site history stack (_site-dock/history-stack.ts). Where the browser has
 *    the Navigation API its canGoBack / canGoForward answer is used directly.
 *
 * Every storage access is wrapped: private windows and blocked site data throw,
 * and the dock must work without memory.
 */

import {
  canGoBack,
  canGoForward,
  type HistoryStack,
  type NavigationKind,
  parseStack,
  recordVisit,
} from "./_site-dock/history-stack";
import { initChatPanel } from "./_site-dock/chat-panel";
import {
  initContentScrollAvoidance,
  PHONE_MAX_WIDTH,
} from "./_site-dock/content-scroll";
import { enforceDockBoundary } from "./_site-dock/dock-boundary";
import { initFavoritesMenu } from "./_site-dock/favorites-menu";
import {
  FOCUS_AVOID_CLASS,
  FOCUS_SHIFT_VAR,
  avoidedElement,
  focusAvoidanceShift,
  isFocusAvoidanceTarget,
} from "./_site-dock/focus-avoid";
import {
  gripTap,
  isDrag,
  isMinimized,
  readMinimized,
  setMinimized,
  syncDockHeight,
} from "./_site-dock/minimize";
import { initOutsidePressCollapse } from "./_site-dock/outside-press";
import { mirrorDockStateToRoot } from "./_site-dock/root-state";
import {
  type DockPosition,
  clampDockToViewport,
  fromPixels,
  parsePosition,
  toPixels,
} from "./_site-dock/position";

const POSITION_KEY = "stx-site-dock-position";
const HISTORY_KEY = "stx-site-dock-history";
const KEY_STEP_PX = 24;

interface NavigationApi {
  canGoBack?: boolean;
  canGoForward?: boolean;
  addEventListener?: (type: string, cb: () => void) => void;
}

function readStorage(store: () => Storage, key: string): string | null {
  try {
    return store().getItem(key);
  } catch {
    return null;
  }
}

function writeStorage(
  store: () => Storage,
  key: string,
  value: string | null,
): void {
  try {
    if (value === null) store().removeItem(key);
    else store().setItem(key, value);
  } catch {
    /* storage unavailable: the dock simply forgets */
  }
}

const local = () => window.localStorage;
const session = () => window.sessionStorage;

function currentUrl(): string {
  return window.location.pathname + window.location.search;
}

function navigationKind(): NavigationKind {
  try {
    const entry = performance.getEntriesByType("navigation")[0] as
      PerformanceNavigationTiming | undefined;
    if (entry?.type) return entry.type as NavigationKind;
  } catch {
    /* fall through */
  }
  return "navigate";
}

class SiteDock {
  private dock: HTMLElement;
  private grabber: HTMLElement | null;
  private back: HTMLButtonElement | null;
  private forward: HTMLButtonElement | null;
  private stack: HistoryStack;
  private scrollCollapsed = false;
  private clearScrollIntent = (): void => {};

  constructor(dock: HTMLElement) {
    this.dock = dock;
    this.grabber = dock.querySelector<HTMLElement>("[data-dock-grabber]");
    this.back = dock.querySelector<HTMLButtonElement>("[data-dock-back]");
    this.forward = dock.querySelector<HTMLButtonElement>("[data-dock-forward]");
    this.stack = parseStack(readStorage(session, HISTORY_KEY));
  }

  init(): void {
    if (this.dock.parentElement !== document.body) {
      document.body.appendChild(this.dock);
    }
    // Page-wide CSS reads the dock state from <html>, never via :has()
    // (_site-dock/root-state.ts).
    mirrorDockStateToRoot(this.dock);
    // The template renders the pill (no open-dock flash over the page);
    // apply the saved preference without rewriting it.
    setMinimized(this.dock, readMinimized(), false);
    this.restorePosition();
    syncDockHeight(this.dock);
    window.addEventListener("resize", () => {
      if (this.scrollCollapsed && window.innerWidth > PHONE_MAX_WIDTH) {
        this.scrollCollapsed = false;
        setMinimized(this.dock, false, false);
      }
      this.restorePosition();
      syncDockHeight(this.dock);
    });
    // Re-park once the stylesheets and fonts have settled. restorePosition()
    // measures the dock's live box, and at DOMContentLoaded that box can still
    // be the unstyled one — the fractions then convert to pixels for the wrong
    // size and the dock (or the minimized pill) parks off-screen with nothing
    // to bring it back until a resize (launcher page #2, 2026-09-27). Skipped
    // mid-drag so a press that started before load is never yanked away.
    // The module itself can execute after load (slow dev servers), so a load
    // already past means re-park now instead of waiting for an event that
    // will never fire.
    const reparkAfterSettle = (): void => {
      if (this.dock.classList.contains("site-dock--dragging")) return;
      this.restorePosition();
      syncDockHeight(this.dock);
    };
    if (document.readyState === "complete") reparkAfterSettle();
    else window.addEventListener("load", reparkAfterSettle);
    if (typeof ResizeObserver !== "undefined") {
      new ResizeObserver(() => syncDockHeight(this.dock)).observe(this.dock);
    }
    this.initDrag();
    this.initFocusAvoidance();
    this.clearScrollIntent = initContentScrollAvoidance(this.dock, () => {
      this.scrollCollapsed = true;
      setMinimized(this.dock, true, false);
      this.avoidFocusedControl(document.activeElement);
    });
    // A press on the page closes the open dock (it is a menu, not a panel).
    initOutsidePressCollapse(this.dock, () => this.toggleMinimized(true));
    this.initHistory();
    initChatPanel(this.dock);
    initFavoritesMenu(this.dock);
  }

  /* ── Keyboard focus visibility ──────────────────────────── */

  private avoidFocusedControl(target: EventTarget | null): void {
    this.dock.classList.remove(FOCUS_AVOID_CLASS);
    this.dock.style.removeProperty(FOCUS_SHIFT_VAR);
    if (
      !isFocusAvoidanceTarget(target) ||
      this.dock.contains(target) ||
      this.dock.classList.contains("site-dock--floating")
    ) {
      return;
    }
    const shift = focusAvoidanceShift(
      this.dock.getBoundingClientRect(),
      avoidedElement(target).getBoundingClientRect(),
    );
    if (shift <= 0) return;
    this.dock.style.setProperty(FOCUS_SHIFT_VAR, `-${shift}px`);
    this.dock.classList.add(FOCUS_AVOID_CLASS);
  }

  private initFocusAvoidance(): void {
    document.addEventListener("focusin", (event) =>
      this.avoidFocusedControl(event.target),
    );
    document.addEventListener("focusout", () => {
      requestAnimationFrame(() =>
        this.avoidFocusedControl(document.activeElement),
      );
    });
  }

  /* ── Position ───────────────────────────────────────────── */

  private viewport() {
    return { width: window.innerWidth, height: window.innerHeight };
  }

  private box() {
    const r = this.dock.getBoundingClientRect();
    return { width: r.width, height: r.height };
  }

  private restorePosition(): void {
    const pos = parsePosition(readStorage(local, POSITION_KEY));
    if (!pos) {
      this.dockToBottom();
      return;
    }
    this.float(pos);
  }

  private float(pos: DockPosition): void {
    this.dock.classList.add("site-dock--floating");
    const box = this.box();
    const vp = this.viewport();
    const { left, top } = toPixels(pos, box, vp);
    // Clamp the RESULT against the live box, not just the fractions: the box
    // above can be stale (pre-stylesheet, or a minimized pill measured while
    // expanded), and then even clamped fractions park a corner off-screen.
    const pinned = clampDockToViewport(left, top, box, vp);
    this.dock.style.left = `${pinned.left}px`;
    this.dock.style.top = `${pinned.top}px`;
  }

  private dockToBottom(): void {
    this.dock.classList.remove("site-dock--floating");
    this.dock.style.removeProperty("left");
    this.dock.style.removeProperty("top");
  }

  private reset(): void {
    writeStorage(local, POSITION_KEY, null);
    this.dockToBottom();
  }

  private settle(left: number, top: number): void {
    const pos = fromPixels(left, top, this.box(), this.viewport());
    writeStorage(local, POSITION_KEY, pos ? JSON.stringify(pos) : null);
    this.restorePosition();
  }

  private toggleMinimized(on: boolean, at?: { x: number; y: number }): void {
    this.clearScrollIntent();
    const before = this.dock.getBoundingClientRect();
    const gripBefore = this.grabber?.getBoundingClientRect();
    const wasFloating = this.dock.classList.contains("site-dock--floating");
    const persist = !this.scrollCollapsed;
    this.scrollCollapsed = false;
    setMinimized(this.dock, on, persist);
    if (!wasFloating) {
      // A bottom-docked launcher stays centred at the exact same anchor. Do
      // not resurrect an old stored floating position just because its width
      // changed while minimizing.
      this.dockToBottom();
      return;
    }

    // Anchor at the CLICK point when known (operator 2026-10-26): the click
    // lands under the cursor after the toggle, so repeated taps never walk
    // the dock. Falls back to the grabber centre (never the box centre —
    // the grip sits off-centre, so centring the box walks it sideways,
    // operator 2026-09-26).
    const boxAfter = this.dock.getBoundingClientRect();
    const gripAfter = this.grabber?.getBoundingClientRect();
    const anchorX = at?.x
      ?? (gripBefore ? gripBefore.left + gripBefore.width / 2 : before.left + before.width / 2);
    const anchorY = at?.y
      ?? (gripBefore ? gripBefore.top + gripBefore.height / 2 : before.top + before.height / 2);
    const gripOffsetX = gripAfter ? gripAfter.left - boxAfter.left : boxAfter.width / 2;
    const gripOffsetY = gripAfter ? gripAfter.top - boxAfter.top : boxAfter.height / 2;
    this.settle(anchorX - gripOffsetX, anchorY - gripOffsetY);
  }

  private initDrag(): void {
    const grabber = this.grabber;
    if (!grabber) return;

    grabber.addEventListener("dblclick", (e) => e.preventDefault());

    grabber.addEventListener("pointerdown", (down: PointerEvent) => {
      if (down.pointerType === "mouse" && down.button !== 0) return;
      down.preventDefault();

      const start = this.dock.getBoundingClientRect();
      const offsetX = down.clientX - start.left;
      const offsetY = down.clientY - start.top;
      let moved = false;
      let left = start.left;
      let top = start.top;

      try {
        grabber.setPointerCapture(down.pointerId);
      } catch {
        /* capture is best-effort */
      }

      const onMove = (e: PointerEvent) => {
        if (e.pointerId !== down.pointerId) return;
        if (
          !moved &&
          !isDrag(e.clientX - down.clientX, e.clientY - down.clientY)
        ) {
          return;
        }
        if (!moved) {
          moved = true;
          this.dock.classList.add("site-dock--floating", "site-dock--dragging");
        }
        const vp = this.viewport();
        left = Math.min(
          Math.max(0, e.clientX - offsetX),
          vp.width - start.width,
        );
        top = Math.min(
          Math.max(0, e.clientY - offsetY),
          vp.height - start.height,
        );
        this.dock.style.left = `${left}px`;
        this.dock.style.top = `${top}px`;
      };

      const onUp = (e: PointerEvent) => {
        if (e.pointerId !== down.pointerId) return;
        grabber.removeEventListener("pointermove", onMove);
        grabber.removeEventListener("pointerup", onUp);
        grabber.removeEventListener("pointercancel", onUp);
        this.dock.classList.remove("site-dock--dragging");
        if (moved) {
          this.settle(left, top);
          return;
        }
        // A cancelled press (e.g. the browser took the gesture) is not a tap.
        if (e.type === "pointercancel") return;
        // Pass the release point: the toggle anchors there, so the grabber
        // lands under the cursor instead of walking by its centre.
        this.toggleMinimized(gripTap(isMinimized(this.dock)) === "minimize", {
          x: e.clientX,
          y: e.clientY,
        });
      };

      grabber.addEventListener("pointermove", onMove);
      grabber.addEventListener("pointerup", onUp);
      grabber.addEventListener("pointercancel", onUp);
    });

    // Keyboard: arrows move the dock, Escape docks it again.
    grabber.addEventListener("keydown", (e: KeyboardEvent) => {
      const delta: Record<string, [number, number]> = {
        ArrowLeft: [-KEY_STEP_PX, 0],
        ArrowRight: [KEY_STEP_PX, 0],
        ArrowUp: [0, -KEY_STEP_PX],
        ArrowDown: [0, KEY_STEP_PX],
      };
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        this.toggleMinimized(!isMinimized(this.dock));
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        this.reset();
        return;
      }
      const step = delta[e.key];
      if (!step) return;
      e.preventDefault();
      const r = this.dock.getBoundingClientRect();
      this.settle(r.left + step[0], r.top + step[1]);
    });
  }

  /* ── Back / Forward ─────────────────────────────────────── */

  private record(kind: NavigationKind): void {
    this.stack = recordVisit(this.stack, currentUrl(), kind);
    writeStorage(session, HISTORY_KEY, JSON.stringify(this.stack));
    this.syncHistoryButtons();
  }

  private syncHistoryButtons(): void {
    const nav = (window as unknown as { navigation?: NavigationApi })
      .navigation;
    const back =
      typeof nav?.canGoBack === "boolean"
        ? nav.canGoBack
        : canGoBack(this.stack);
    const forward =
      typeof nav?.canGoForward === "boolean"
        ? nav.canGoForward
        : canGoForward(this.stack);
    if (this.back) this.back.disabled = !back;
    if (this.forward) this.forward.disabled = !forward;
  }

  private initHistory(): void {
    this.record(navigationKind());

    this.back?.addEventListener("click", () => history.back());
    this.forward?.addEventListener("click", () => history.forward());

    // Restored from the back/forward cache: the page did not reload, but the
    // user did move along the history.
    window.addEventListener("pageshow", (e: PageTransitionEvent) => {
      if (e.persisted) this.record("back_forward");
    });
    // Same-document moves: workspace modules switch with pushState
    // (app-navigation-history.ts), and Back / Forward over those fire popstate.
    window.addEventListener("popstate", () => this.record("back_forward"));
    const push = history.pushState.bind(history);
    history.pushState = (...args: Parameters<History["pushState"]>) => {
      push(...args);
      this.record("navigate");
    };
    // replaceState rewrites the CURRENT entry's URL; keep the record in step,
    // or a later Back would look for a URL the history no longer holds.
    const replace = history.replaceState.bind(history);
    history.replaceState = (...args: Parameters<History["replaceState"]>) => {
      replace(...args);
      const { entries, index } = this.stack;
      if (index >= 0) {
        const next = entries.slice();
        next[index] = currentUrl();
        this.stack = { entries: next, index };
        writeStorage(session, HISTORY_KEY, JSON.stringify(this.stack));
      }
    };

    const nav = (window as unknown as { navigation?: NavigationApi })
      .navigation;
    nav?.addEventListener?.("currententrychange", () =>
      this.syncHistoryButtons(),
    );
  }
}

function initSiteDock(): void {
  const dock = enforceDockBoundary(document, window.self !== window.top);
  if (!dock || dock.dataset.siteDockReady === "1") return;
  dock.dataset.siteDockReady = "1";
  new SiteDock(dock).init();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initSiteDock);
} else {
  initSiteDock();
}

export { SiteDock };
