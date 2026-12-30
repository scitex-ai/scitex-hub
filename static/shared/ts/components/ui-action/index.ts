/**
 * UI Action Executor — browser-side handler for the AI's `ui_action` tool.
 * The server skips MCP execution; the browser intercepts and drives the DOM.
 *
 * Supported actions:
 *   navigate | highlight | scroll | fill | click | clear |
 *   open-file | flash-file | write-scratch | append-scratch
 *
 * Steps may come from text the AI read or from a program in the workspace.
 * Those that only show something run at once, and so does opening a page of
 * this site. A click and a fill ask the person first (question.ts), each time.
 */

import { escapeHtml } from "@/utils/escape-html";
import { clearHighlights, highlightElement } from "../_product-tour/ui";
import { askPerson, type Sender } from "./question";
import { fillWish, pressWish, type Wish } from "./target";

export interface UIStep {
  action:
    | "navigate"
    | "highlight"
    | "scroll"
    | "fill"
    | "click"
    | "clear"
    | "open-file"
    | "flash-file"
    | "write-scratch"
    | "append-scratch";
  url?: string;
  selector?: string;
  message?: string;
  value?: string;
  position?: "top" | "bottom" | "left" | "right";
  path?: string; // File path for open-file and flash-file actions
  flashType?: "create" | "edit" | "delete"; // Flash type for flash-file action
  content?: string; // Content for write-scratch / append-scratch actions
}

export interface UIActionArgs {
  steps: UIStep[];
  delay_ms?: number;
}

// Active tooltip so we can clean up between steps
let activeTooltip: HTMLElement | null = null;

function removeTooltip(): void {
  if (activeTooltip) {
    activeTooltip.remove();
    activeTooltip = null;
  }
}

function showTooltip(
  element: Element,
  message: string,
  position: "top" | "bottom" | "left" | "right" = "bottom",
): void {
  removeTooltip();

  activeTooltip = document.createElement("div");
  activeTooltip.className = "product-tour-tooltip visible";
  activeTooltip.style.zIndex = "10002";
  activeTooltip.innerHTML = `
    <div class="product-tour-tooltip-content">
      <p class="product-tour-description" style="margin:0">${escapeHtml(message)}</p>
    </div>
    <div class="product-tour-arrow"></div>
  `;
  document.body.appendChild(activeTooltip);

  // Position relative to element
  requestAnimationFrame(() => {
    if (!activeTooltip) return;
    const rect = element.getBoundingClientRect();
    const tRect = activeTooltip.getBoundingClientRect();
    const gap = 12;
    const padding = 16;
    const arrow = activeTooltip.querySelector(
      ".product-tour-arrow",
    ) as HTMLElement;

    let top = 0;
    let left = 0;
    arrow.className = "product-tour-arrow";

    switch (position) {
      case "bottom":
        top = rect.bottom + gap;
        left = rect.left + rect.width / 2 - tRect.width / 2;
        arrow.classList.add("arrow-top");
        break;
      case "top":
        top = rect.top - tRect.height - gap;
        left = rect.left + rect.width / 2 - tRect.width / 2;
        arrow.classList.add("arrow-bottom");
        break;
      case "left":
        top = rect.top + rect.height / 2 - tRect.height / 2;
        left = rect.left - tRect.width - gap;
        arrow.classList.add("arrow-right");
        break;
      case "right":
        top = rect.top + rect.height / 2 - tRect.height / 2;
        left = rect.right + gap;
        arrow.classList.add("arrow-left");
        break;
    }

    left = Math.max(
      padding,
      Math.min(left, window.innerWidth - tRect.width - padding),
    );
    top = Math.max(
      padding,
      Math.min(top, window.innerHeight - tRect.height - padding),
    );

    activeTooltip.style.top = `${top}px`;
    activeTooltip.style.left = `${left}px`;

    const arrowLeft = rect.left + rect.width / 2 - left;
    arrow.style.left = `${Math.max(20, Math.min(arrowLeft, tRect.width - 20))}px`;
  });
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** Signing out answers a plain visit, so it is not a page for a step to open. */
const SIGN_OUT = /\/(?:logout|signout)\b/i;

/** The page of this site a step opens; null for any other address. */
function pageOfThisSite(url: unknown): URL | null {
  if (typeof url !== "string" || url.trim() === "") return null;
  try {
    const target = new URL(url, document.baseURI);
    // Not the origin alone: a blob: address has the origin of its page.
    const isHere =
      target.protocol === window.location.protocol && target.host === window.location.host;
    return isHere && !SIGN_OUT.test(decodeURIComponent(target.pathname)) ? target : null;
  } catch {
    return null;
  }
}

/** After this many "no" in a row the page asks no more until it is loaded again. */
const MOST_REFUSALS = 3;
let refusals = 0;

function isSameWish(a: Wish, b: Wish | null): boolean {
  const keys = ["element", "name", "place", "address", "value"] as const;
  return b !== null && keys.every((key) => a[key] === b[key]);
}

/** Ask, then do it when the person agreed and the page still is what was asked about. */
async function doIfAgreed(find: () => Wish | null, sender: Sender): Promise<boolean> {
  const wish = find();
  if (!wish) {
    console.warn("[ui-action] Nothing here that a step may press or fill");
    return false;
  }
  if (refusals >= MOST_REFUSALS) {
    console.warn("[ui-action] Not asked again on this page");
    return false;
  }
  // Nothing a step drew stands beside the question.
  clearHighlights();
  removeTooltip();
  const page = window.location.href;
  if (!(await askPerson(wish, sender))) {
    refusals += 1;
    return false;
  }
  refusals = 0;
  if (window.location.href !== page || !isSameWish(wish, find())) {
    console.warn("[ui-action] The page changed after the question");
    return false;
  }
  wish.run();
  return true;
}

/** Do one step; false ends the run. */
async function executeStep(step: UIStep, sender: Sender): Promise<boolean> {
  switch (step.action) {
    case "navigate": {
      const target = pageOfThisSite(step.url);
      if (!target) {
        console.warn("[ui-action] Address not opened");
        return false;
      }
      const isOnThisPage =
        target.hash !== "" && target.href.split("#")[0] === window.location.href.split("#")[0];
      window.location.href = target.href;
      // On another page, the steps after this one are lost.
      return isOnThisPage;
    }

    case "highlight": {
      if (!step.selector) break;
      const el = document.querySelector(step.selector);
      if (!el) break;
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      await sleep(300);
      highlightElement(el);
      if (step.message)
        showTooltip(el, step.message, step.position ?? "bottom");
      break;
    }

    case "scroll": {
      if (!step.selector) break;
      const el = document.querySelector(step.selector);
      if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
      break;
    }

    case "fill":
    case "click": {
      const { action, selector, value } = step;
      if (!selector) return false;
      const find = (): Wish | null => {
        const el = document.querySelector<HTMLElement>(selector);
        if (!el) return null;
        return action === "click" ? pressWish(el) : fillWish(el, String(value ?? ""));
      };
      return doIfAgreed(find, sender);
    }

    case "clear":
      clearHighlights();
      removeTooltip();
      break;

    case "open-file": {
      const viewer = (window as any).workspaceViewer;
      if (step.path && viewer) {
        // Auto-expand viewer pane if collapsed
        const sidebar = document.getElementById("ws-viewer-sidebar");
        if (sidebar?.classList.contains("collapsed")) {
          sidebar.classList.remove("collapsed");
          const savedWidth = localStorage.getItem("ws-viewer-width");
          sidebar.style.width = savedWidth ? `${savedWidth}px` : "480px";
        }
        await viewer.openFile(step.path);
      }
      break;
    }

    case "flash-file": {
      if (step.path) {
        flashFileTreeNode(step.path, step.flashType ?? "edit");
      }
      break;
    }

    case "write-scratch":
    case "append-scratch":
      // Scratch buffer (CONTEXT.md) has been removed
      console.warn(
        "[ui-action] Scratch buffer actions are no longer supported",
      );
      break;
  }
  return true;
}

async function runSteps(args: UIActionArgs, sender: Sender): Promise<boolean> {
  const delay = Math.min(Math.max(args.delay_ms ?? 900, 0), 5000);
  for (const step of args.steps) {
    if (!(await executeStep(step, sender))) return false;
    await sleep(delay);
  }
  return true;
}

let lastRun: Promise<boolean> = Promise.resolve(true);

/**
 * Run *args*' steps after the steps already running, so that no other step
 * runs while a question is open. False when the run ended before its last step.
 */
export function runUIActions(args: UIActionArgs, sender: Sender): Promise<boolean> {
  lastRun = lastRun
    .then(() => runSteps(args, sender))
    .catch((err) => {
      console.error("[ui-action] Steps stopped", err);
      return false;
    });
  return lastRun;
}

/* ============================================================
   File tree flash feedback
   ============================================================ */

/** Apply a brief color flash to an element */
function flashElement(
  el: HTMLElement,
  type: "create" | "edit" | "delete",
): void {
  const className = `wft-flash-${type}`;
  // Remove any existing flash classes
  el.classList.remove("wft-flash-create", "wft-flash-edit", "wft-flash-delete");
  // Force reflow to restart animation if re-triggered
  void el.offsetWidth;
  el.classList.add(className);
  el.addEventListener(
    "animationend",
    () => {
      el.classList.remove(className);
    },
    { once: true },
  );
}

/** Flash a file tree node to indicate create/edit/delete */
export function flashFileTreeNode(
  filePath: string,
  type: "create" | "edit" | "delete" = "edit",
): void {
  // Try exact data-path match first
  const node = document.querySelector(
    `.wft-item[data-path="${CSS.escape(filePath)}"]`,
  ) as HTMLElement | null;

  if (node) {
    flashElement(node, type);
    return;
  }

  // Fallback: match by path suffix (handles relative vs absolute differences)
  const candidates = document.querySelectorAll(".wft-item[data-path]");
  for (const el of candidates) {
    const elPath = (el as HTMLElement).dataset.path;
    if (elPath && (elPath.endsWith(filePath) || filePath.endsWith(elPath))) {
      flashElement(el as HTMLElement, type);
      return;
    }
  }
}

// Expose globally so agents and WebSocket handlers can call it
(window as any).flashFileTreeNode = flashFileTreeNode;
