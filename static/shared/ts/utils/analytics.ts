/**
 * Analytics Utility Module
 * Centralized Umami event tracking for SciTeX modules
 *
 * Privacy-conscious: Umami doesn't use cookies and only tracks anonymous events
 */

// Module categories for consistent naming
export type ModuleCategory =
  | "files"
  | "scholar"
  | "code"
  | "vis"
  | "writer"
  | "tools"
  | "explore"
  | "server_status"
  | "auth"
  | "settings";

// Event types for each module
export type ModuleEvent =
  // Page views
  | "module_view"
  // Files actions
  | "file_upload"
  | "file_download"
  | "folder_create"
  // Scholar actions
  | "paper_search"
  | "paper_save"
  | "citation_export"
  // Code actions
  | "code_run"
  | "code_save"
  | "terminal_open"
  // Vis actions
  | "chart_create"
  | "chart_export"
  // Writer actions
  | "document_create"
  | "document_export"
  // Tools actions
  | "tool_use"
  // Auth actions
  | "sign_up"
  | "sign_in"
  | "email_verified";

declare global {
  interface Window {
    umami?: {
      track: (eventName: string, data?: Record<string, unknown>) => void;
    };
  }
}

/**
 * Check if Umami is available
 */
function isUmamiAvailable(): boolean {
  return (
    typeof window !== "undefined" && typeof window.umami?.track === "function"
  );
}

/**
 * Track a generic event to Umami
 * @param eventName - The event name (e.g., 'module_view', 'file_upload')
 * @param category - The module category (e.g., 'files', 'scholar')
 * @param label - Optional label for additional context (avoid PII)
 */
export function trackEvent(
  eventName: ModuleEvent | string,
  category: ModuleCategory | string,
  label?: string,
): void {
  if (!isUmamiAvailable()) {
    return;
  }

  const data: Record<string, string> = {
    category,
  };

  if (label) {
    data.label = label;
  }

  window.umami!.track(eventName, data);
}

/**
 * Track module page view
 * Call this when a user navigates to a module
 * @param module - The module being viewed
 */
export function trackModuleView(module: ModuleCategory): void {
  trackEvent("module_view", module);
}

/**
 * Track file operations (without file names for privacy)
 */
export function trackFileOperation(
  operation: "file_upload" | "file_download" | "folder_create",
): void {
  trackEvent(operation, "files");
}

/**
 * Track scholar actions (without search queries for privacy)
 */
export function trackScholarAction(
  action: "paper_search" | "paper_save" | "citation_export",
): void {
  trackEvent(action, "scholar");
}

/**
 * Track code actions
 */
export function trackCodeAction(
  action: "code_run" | "code_save" | "terminal_open",
): void {
  trackEvent(action, "code");
}

/**
 * Track visualization actions
 */
export function trackVisAction(action: "chart_create" | "chart_export"): void {
  trackEvent(action, "vis");
}

/**
 * Track writer actions
 */
export function trackWriterAction(
  action: "document_create" | "document_export",
): void {
  trackEvent(action, "writer");
}

/**
 * Track tool usage (with tool type, not user content)
 * @param toolType - Generic tool type (e.g., 'converter', 'formatter')
 */
export function trackToolUse(toolType: string): void {
  trackEvent("tool_use", "tools", toolType);
}

/**
 * Auto-track module view on page load
 * Add data-track-module="module_name" to body or main container
 */
export function initAutoTracking(): void {
  if (typeof document === "undefined") return;

  document.addEventListener("DOMContentLoaded", () => {
    const trackElement = document.querySelector("[data-track-module]");
    if (trackElement) {
      const module = trackElement.getAttribute(
        "data-track-module",
      ) as ModuleCategory;
      if (module) {
        trackModuleView(module);
      }
    }
  });
}

/**
 * Funnel events fired by the browser (the rest are sent by the server).
 *
 * Any element carrying `data-funnel-event="<name>"` reports `<name>` when it
 * is clicked, so a template only needs the attribute (e.g. a Buy-credit
 * button: `data-funnel-event="credit_purchase_started"`). Coarse properties
 * may ride along as `data-funnel-prop-<key>="<slug>"` — never personal data.
 * The name list lives in apps/infra/accounts_app/funnel_events.py
 * (CLIENT_EVENTS); a test checks every template attribute against it.
 */
const FUNNEL_NAME = /^[a-z][a-z0-9_]{0,39}$/;
const FUNNEL_VALUE = /^[a-z0-9][a-z0-9_.-]{0,31}$/;
const FUNNEL_PROP_PREFIX = "funnelProp";

export function funnelEventFor(
  target: EventTarget | null,
): { name: string; data: Record<string, string> } | null {
  if (!(target instanceof Element)) return null;
  const el = target.closest<HTMLElement>("[data-funnel-event]");
  if (!el) return null;
  const name = el.dataset.funnelEvent || "";
  if (!FUNNEL_NAME.test(name)) return null;
  const data: Record<string, string> = {};
  for (const [key, value] of Object.entries(el.dataset)) {
    if (!key.startsWith(FUNNEL_PROP_PREFIX) || key === FUNNEL_PROP_PREFIX) {
      continue;
    }
    const prop = key.slice(FUNNEL_PROP_PREFIX.length).toLowerCase();
    if (value && FUNNEL_VALUE.test(value)) data[prop] = value;
  }
  return { name, data };
}

export function initFunnelTracking(): void {
  if (typeof document === "undefined") return;
  // Capture phase: runs before a submit button's form navigates away.
  document.addEventListener(
    "click",
    (event) => {
      const hit = funnelEventFor(event.target);
      if (!hit || !isUmamiAvailable()) return;
      try {
        window.umami!.track(hit.name, hit.data);
      } catch {
        // Analytics must never break the click it observes.
      }
    },
    true,
  );
}

// Auto-initialize tracking when module is imported
initAutoTracking();
initFunnelTracking();
