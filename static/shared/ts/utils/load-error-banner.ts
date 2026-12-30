/**
 * Load-error banner: no hub page may fail silently (UX standard).
 *
 * One banner, at the top under the site header, the first time any of these
 * happens on a page view (never more than one):
 *
 * - a script or stylesheet fails to load (404, network, CDN gone);
 * - the Vite tag could not emit a script ("missing entry"): it renders a
 *   `<template data-stx-load-error>` marker, found here;
 * - an uncaught error or unhandled promise rejection during start-up
 *   (before the load event + STARTUP_GRACE_MS);
 * - a dead click: a control inside `[data-stx-needs-js]` is pressed after
 *   load, but the page script never marked that region `data-stx-ready`.
 *
 * Operator 2026-12-06: on an iPhone the password page "simply did nothing";
 * pages that silently do nothing are very bad UX, errors belong in a banner
 * at the top. 2026-10-16 FigRecipe blank-shell report: same shape.
 *
 * Errors that happen before this deferred module runs are not lost: the
 * inline bootstrap (global_base_partials/load_error_bootstrap.html) queues
 * them on `window.__stxLoadErrors`, drained here. Pages without it still get
 * this module's own listeners.
 *
 * A file of our own that fails while the page starts is tried once more first:
 * the page loads itself again, at most once in RELOAD_AGAIN_MS, and the banner
 * comes only if that did not help. Browsers drop running requests when the
 * network changes (a train, a laptop leaving its desk). Never after a form was
 * sent (it would be sent twice) and never once the user has typed or pressed
 * anything. seri-09's trial, 2026-12-23.
 *
 * Not shown for harmless noise: images and non-stylesheet links (preload,
 * icons), browser-extension URLs, optional analytics (Cloudflare beacon,
 * anything tagged data-stx-resource-role="analytics"), stylesheets tagged
 * data-stx-resource-role="optional" (web fonts, icons), "Script error." with
 * no file (opaque cross-origin, usually extensions), ResizeObserver loop
 * notices, aborted requests, and anything after the page starts unloading
 * (cancelled navigations).
 *
 * User text comes from `#stx-load-error-strings` (translated by Django);
 * the technical detail goes to a collapsed "Details" line and the console.
 * Each occurrence is reported once per page view as a `stx:load-error`
 * window event; the quick-feedback recorder keeps it (kind only, no URL, no
 * personal data) for the user's next feedback message.
 *
 * Self-contained: no imports, no framework, no dependency on any bundle.
 */

const BANNER_ID = "stx-load-error-banner";
const STARTUP_GRACE_MS = 5000;
const RELOAD_AGAIN_MS = 60000;
const RELOADED_KEY = "stx:load-error:reloaded-at";

type Queued =
  | { type: "error"; target: EventTarget | null; message?: string; filename?: string }
  | { type: "rejection"; reason: unknown }
  | { type: "marker"; detail: string }
  | { type: "deadclick"; detail: string };

interface StxWindow extends Window {
  __stxLoadErrors?: Queued[] & { push: (...items: Queued[]) => number };
}

let shown = false;
let loadedAt: number | null = null;
let leaving = false;
let touched = false;

const FALLBACK = {
  message: "Something on this page failed to load.",
  reload: "Reload",
  dismiss: "Dismiss",
  details: "Details",
};

function strings(): typeof FALLBACK {
  const el = document.getElementById("stx-load-error-strings");
  const d = el?.dataset ?? {};
  return {
    message: d.message || FALLBACK.message,
    reload: d.reload || FALLBACK.reload,
    dismiss: d.dismiss || FALLBACK.dismiss,
    details: d.details || FALLBACK.details,
  };
}

/**
 * Put the banner IN the page flow right under the site header (after the
 * server's messages, where Django alerts already sit), so it pushes the
 * content down instead of covering the page title. Pages without the
 * header (embedded tools) get it at the top of <body>.
 */
function placeBanner(banner: HTMLElement): void {
  const anchor =
    document.querySelector<HTMLElement>(".django-messages-container") ||
    document.querySelector<HTMLElement>(".global-header, [data-site-header]");
  if (anchor && anchor.parentElement) anchor.after(banner);
  else document.body.prepend(banner);
}

function showBanner(detail: string, kind: string): void {
  // One banner per page view, even if this module were loaded twice.
  if (shown || document.getElementById(BANNER_ID)) return;
  shown = true;
  console.error("[load-error] " + kind + ": " + detail);
  window.dispatchEvent(new CustomEvent("stx:load-error", { detail: { kind } }));

  const t = strings();
  const banner = document.createElement("div");
  banner.id = BANNER_ID;
  banner.setAttribute("role", "alert");
  banner.setAttribute("aria-live", "assertive");
  banner.setAttribute("data-kind", kind);
  banner.style.cssText = [
    // In the flow (see placeBanner): it takes space, never overlays.
    "position:relative",
    "z-index:2",
    "flex:none",
    "margin:8px auto",
    // Kept from the floating version: the box never swallows taps; the
    // controls opt back in.
    "pointer-events:none",
    "box-sizing:border-box",
    "width:min(92vw,640px)",
    "overflow-wrap:anywhere",
    "word-break:break-word",
    // Longhands only: jsdom drops a whole cssText block on shorthand mixes.
    "background-color:var(--stx-navy-900,#1a2a40)",
    "color:#ffffff",
    "border-left-width:4px",
    "border-left-style:solid",
    "border-left-color:var(--stx-gold-500,#b8956a)",
    "border-radius:8px",
    "padding:10px 12px",
    "font-family:var(--base-font-family,system-ui,sans-serif)",
    "font-size:14px",
    "line-height:1.45",
    "box-shadow:0 8px 30px rgba(0,0,0,.35)",
  ].join(";");

  const row = document.createElement("div");
  row.style.cssText = "display:flex;align-items:center;gap:8px;flex-wrap:wrap";
  const text = document.createElement("span");
  text.style.cssText = "flex:1 1 180px;font-weight:600";
  text.textContent = t.message;
  const reload = document.createElement("button");
  reload.type = "button";
  reload.textContent = t.reload;
  reload.style.cssText = [
    "background-color:var(--stx-gold-500,#b8956a)",
    "color:#1a2a40",
    "border:0",
    "border-radius:6px",
    "min-height:36px",
    "padding:0 14px",
    "font-weight:600",
    "font-size:14px",
    "cursor:pointer",
    "pointer-events:auto",
  ].join(";");
  reload.addEventListener("click", () => window.location.reload());
  const dismiss = document.createElement("button");
  dismiss.type = "button";
  dismiss.textContent = "×";
  dismiss.setAttribute("aria-label", t.dismiss);
  dismiss.title = t.dismiss;
  dismiss.style.cssText = [
    "background-color:transparent",
    "color:#ffffff",
    "border:1px solid rgba(255,255,255,.35)",
    "border-radius:6px",
    "min-width:36px",
    "min-height:36px",
    "font-size:18px",
    "line-height:1",
    "cursor:pointer",
    "pointer-events:auto",
  ].join(";");
  dismiss.addEventListener("click", () => banner.remove());
  row.append(text, reload, dismiss);

  const more = document.createElement("details");
  more.style.cssText = "margin-top:4px;font-size:12px;opacity:.85;pointer-events:auto";
  const summary = document.createElement("summary");
  summary.textContent = t.details;
  summary.style.cssText = "cursor:pointer";
  const code = document.createElement("code");
  code.style.cssText = "display:block;margin-top:4px;font-size:12px";
  code.textContent = detail;
  more.append(summary, code);

  banner.append(row, more);
  placeBanner(banner);
}

function isOptionalAnalyticsScript(el: HTMLElement, src: string): boolean {
  if (el.getAttribute("data-stx-resource-role") === "analytics") return true;
  let url: URL;
  try {
    url = new URL(src, window.location.href);
  } catch {
    return false;
  }
  // Cloudflare injects this optional Web Analytics beacon at the edge.
  // Blocking analytics must not look like a broken application. Match the
  // exact origin/path; app bundles and authentication scripts stay visible.
  return (
    url.origin === "https://static.cloudflareinsights.com" &&
    /^\/beacon\.min\.js(?:\/v[a-f0-9]+)?$/.test(url.pathname)
  );
}

function isExtensionUrl(src: string): boolean {
  return /^(chrome|moz|safari-web|ms-browser)-extension:/i.test(src);
}

function describeTarget(target: EventTarget | null): string | null {
  const el = target as HTMLElement | null;
  if (!el || !el.tagName) return null;
  const tag = el.tagName.toLowerCase();
  if (tag === "link") {
    // A failed preload, icon or manifest does not break the page.
    const rel = (el.getAttribute("rel") || "stylesheet").toLowerCase();
    if (!rel.split(/\s+/).includes("stylesheet")) return null;
    // Nor does a stylesheet the page marks optional (web fonts, icon sets):
    // the page still reads without it.
    if (el.getAttribute("data-stx-resource-role") === "optional") return null;
  } else if (tag !== "script") {
    return null; // images, media, frames: not a broken page
  }
  const src =
    el.getAttribute("src") || el.getAttribute("href") || el.getAttribute("data-entry") || tag;
  if (isExtensionUrl(src)) return null;
  if (tag === "script" && isOptionalAnalyticsScript(el, src)) return null;
  return src.split("/").pop() || tag;
}

function inStartup(): boolean {
  return loadedAt === null || Date.now() - loadedAt <= STARTUP_GRACE_MS;
}

function isOwnFile(target: EventTarget | null): boolean {
  const el = target as HTMLElement;
  const src = el.getAttribute("src") || el.getAttribute("href");
  if (!src) return false;
  try {
    return new URL(src, window.location.href).origin === window.location.origin;
  } catch {
    return false;
  }
}

/** Load the page once more instead of showing the banner; false = show it. */
function loadOnceMore(target: EventTarget | null): boolean {
  const method = document.getElementById("stx-load-error-strings")?.dataset.method;
  if (method !== "GET" || touched || !inStartup() || !isOwnFile(target)) return false;
  try {
    const last = Number(window.sessionStorage.getItem(RELOADED_KEY) || 0);
    if (Date.now() - last < RELOAD_AGAIN_MS) return false;
    window.sessionStorage.setItem(RELOADED_KEY, String(Date.now()));
  } catch {
    return false; // no storage: a second failure could not be told from the first
  }
  leaving = true;
  window.location.reload();
  return true;
}

function isNoiseMessage(message: string, filename: string): boolean {
  if (/^Script error\.?$/i.test(message) && !filename) return true;
  if (/ResizeObserver loop/i.test(message)) return true;
  return isExtensionUrl(filename);
}

function isAbort(reason: unknown): boolean {
  const r = reason as { name?: string; message?: string } | null;
  return !!r && (r.name === "AbortError" || /aborted|cancell?ed/i.test(String(r.message || "")));
}

function handle(item: Queued): void {
  if (shown || leaving) return;
  if (item.type === "marker") return showBanner(item.detail, "missing-entry");
  if (item.type === "deadclick") return showBanner(item.detail, "dead-click");
  if (item.type === "error") {
    const resource = describeTarget(item.target);
    if (resource) {
      if (!loadOnceMore(item.target)) showBanner(resource, "resource");
      return;
    }
    const message = item.message || "";
    const filename = item.filename || "";
    if (!message || !inStartup() || isNoiseMessage(message, filename)) return;
    return showBanner(message + (filename ? " (" + filename.split("/").pop() + ")" : ""), "error");
  }
  if (item.type === "rejection") {
    if (!inStartup() || isAbort(item.reason)) return;
    const r = item.reason as { message?: string } | null;
    return showBanner(String((r && r.message) || item.reason || "unhandled rejection"), "rejection");
  }
}

function scanMarkers(): void {
  document.querySelectorAll<HTMLElement>("[data-stx-load-error]").forEach((el) => {
    handle({ type: "marker", detail: el.dataset.stxDetail || el.dataset.stxLoadError || "" });
  });
}

function onDeadClick(event: Event): void {
  if (loadedAt === null) return; // scripts may still be arriving
  const target = event.target instanceof Element ? event.target : null;
  const control = target?.closest("button, a[href], [role='button'], input, select, textarea");
  const region = control?.closest<HTMLElement>("[data-stx-needs-js]");
  if (!control || !region || region.hasAttribute("data-stx-ready")) return;
  handle({ type: "deadclick", detail: "#" + (region.id || region.className || "region") });
}

function initLoadErrorBanner(): void {
  const w = window as StxWindow;
  const queue = w.__stxLoadErrors;
  if (queue) {
    // The inline bootstrap is already listening: drain it, then take over.
    queue.splice(0).forEach(handle);
    queue.push = (...items: Queued[]) => {
      items.forEach(handle);
      return 0;
    };
  } else {
    window.addEventListener(
      "error",
      (event) =>
        handle({
          type: "error",
          target: event.target,
          message: (event as ErrorEvent).message,
          filename: (event as ErrorEvent).filename,
        }),
      true, // capture: resource errors do not bubble
    );
    window.addEventListener("unhandledrejection", (event) =>
      handle({ type: "rejection", reason: event.reason }),
    );
  }
  const markLoaded = () => {
    loadedAt = Date.now();
    scanMarkers();
  };
  if (document.readyState === "complete") markLoaded();
  else window.addEventListener("load", markLoaded);
  if (document.readyState !== "loading") scanMarkers();
  else document.addEventListener("DOMContentLoaded", scanMarkers);
  window.addEventListener("pagehide", () => (leaving = true));
  window.addEventListener("beforeunload", () => (leaving = true));
  document.addEventListener("click", onDeadClick, true);
  for (const kind of ["keydown", "input", "pointerdown"]) {
    document.addEventListener(kind, () => (touched = true), { capture: true, once: true });
  }
}

initLoadErrorBanner();

export { initLoadErrorBanner, BANNER_ID, STARTUP_GRACE_MS, RELOAD_AGAIN_MS };
