/**
 * Tests for static/shared/ts/utils/ui.ts
 */

import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { showToast } from "@/utils/ui";

describe("showToast", () => {
  beforeEach(() => {
    document.body.innerHTML = `<header class="global-header"></header>`;
  });

  afterEach(() => {
    document.body.innerHTML = "";
    vi.restoreAllMocks();
  });

  it("keeps the classic top-right box for callers that pass no options", () => {
    showToast("Saved", "success");
    const toast = document.querySelector(".alert") as HTMLElement;
    expect(toast.className).toContain("alert-success");
    expect(toast.style.top).toBe("20px");
    expect(toast.style.right).toBe("20px");
    expect(toast.style.minWidth).toBe("300px");
  });

  it("places an anchored notice just below the header, in brand colours", () => {
    const header = document.querySelector(".global-header") as HTMLElement;
    vi.spyOn(header, "getBoundingClientRect").mockReturnValue({ bottom: 64 } as DOMRect);
    showToast("First project created", "success", 0, { belowHeader: true });
    const toast = document.querySelector(".stx-toast--below-header") as HTMLElement;
    expect(toast.style.top).toBe("72px");
    expect(toast.style.background).toContain("--stx-navy-900");
    expect(toast.textContent).toBe("First project created");
  });

  it("never starts above the header bottom edge", () => {
    const header = document.querySelector(".global-header") as HTMLElement;
    vi.spyOn(header, "getBoundingClientRect").mockReturnValue({ bottom: 90 } as DOMRect);
    showToast("x", "success", 0, { belowHeader: true });
    const toast = document.querySelector(".stx-toast--below-header") as HTMLElement;
    expect(parseFloat(toast.style.top)).toBeGreaterThanOrEqual(90);
  });

  it("falls back to a small inset when there is no header", () => {
    document.body.innerHTML = "";
    showToast("x", "success", 0, { belowHeader: true });
    const toast = document.querySelector(".stx-toast--below-header") as HTMLElement;
    expect(toast.style.top).toBe("16px");
  });

  it("removes the anchored notice after its duration", () => {
    vi.useFakeTimers();
    showToast("x", "success", 4000, { belowHeader: true });
    vi.advanceTimersByTime(4001);
    expect(document.querySelector(".stx-toast--below-header")).toBeNull();
    vi.useRealTimers();
  });
});


// =============================================================================
// Source Code Reference (auto-generated, do not edit below this line)
// =============================================================================
// Source: static/shared/ts/utils/ui.ts
// =============================================================================

// /**
//  * UI Utility Module
//  * Common UI interaction helpers
//  */
//
// console.log(
//   "[DEBUG] /home/ywatanabe/proj/scitex-hub/static/ts/utils/ui.ts loaded",
// );
// export type ToastType = "success" | "error" | "warning" | "info";
//
// /**
//  * Show a toast notification
//  */
// export function showToast(
//   message: string,
//   type: ToastType = "info",
//   duration: number = 5000,
// ): void {
//   const toast = document.createElement("div");
//   toast.className = `alert alert-${type === "error" ? "danger" : type} alert-dismissible fade show`;
//   toast.setAttribute("role", "alert");
//   toast.style.cssText = `
//         position: fixed;
//         top: 20px;
//         right: 20px;
//         z-index: 9999;
//         min-width: 300px;
//         box-shadow: 0 4px 6px rgba(0, 0, 0, 0.1);
//     `;
//
//   toast.innerHTML = `
//         ${message}
//         <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
//     `;
//
//   document.body.appendChild(toast);
//
//   if (duration > 0) {
//     setTimeout(() => {
//       toast.remove();
//     }, duration);
//   }
// }
//
// /**
//  * Show a status message in a specific container
//  */
// export function showStatus(
//   message: string,
//   type: ToastType,
//   containerId?: string,
// ): void {
//   const container = containerId
//     ? document.getElementById(containerId)
//     : document.body;
//   if (!container) return;
//
//   const status = document.createElement("div");
//   status.className = `alert alert-${type === "error" ? "danger" : type}`;
//   status.textContent = message;
//   status.style.margin = "10px 0";
//
//   if (containerId) {
//     const existing = container.querySelector(".alert");
//     if (existing) existing.remove();
//     container.appendChild(status);
//   } else {
//     document.body.insertBefore(status, document.body.firstChild);
//   }
//
//   setTimeout(() => status.remove(), 5000);
// }
//
// /**
//  * Disable/enable button with loading state
//  */
// export function setButtonLoading(
//   button: HTMLElement,
//   isLoading: boolean,
//   loadingText: string = "Loading...",
// ): void {
//   const originalText = button.textContent;
//   const originalHTML = button.innerHTML;
//
//   if (isLoading) {
//     button.setAttribute("disabled", "true");
//     button.innerHTML = `<i class="fas fa-spinner fa-spin me-2"></i>${loadingText}`;
//   } else {
//     button.removeAttribute("disabled");
//     button.textContent = originalText;
//     button.innerHTML = originalHTML;
//   }
// }
//
// /**
//  * Show/hide loading spinner
//  */
// export function showSpinner(containerId: string, show: boolean = true): void {
//   const container = document.getElementById(containerId);
//   if (!container) return;
//
//   if (show) {
//     const spinner = document.createElement("div");
//     spinner.className = "spinner-container";
//     spinner.innerHTML = `
//             <div class="spinner-border text-primary" role="status">
//                 <span class="visually-hidden">Loading...</span>
//             </div>
//         `;
//     container.appendChild(spinner);
//   } else {
//     const spinner = container.querySelector(".spinner-container");
//     if (spinner) spinner.remove();
//   }
// }
//
// /**
//  * Modal helper to show/hide modals
//  */
// export class Modal {
//   private element: HTMLElement;
//   private bootstrap?: any;
//
//   constructor(elementId: string) {
//     const el = document.getElementById(elementId);
//     if (!el) {
//       throw new Error(`Modal element with id "${elementId}" not found`);
//     }
//     this.element = el;
//
//     // Try to get Bootstrap modal instance
//     if ((window as any).bootstrap) {
//       this.bootstrap = new (window as any).bootstrap.Modal(el);
//     }
//   }
//
//   show(): void {
//     if (this.bootstrap) {
//       this.bootstrap.show();
//     } else {
//       this.element.setAttribute("style", "display: flex;");
//     }
//   }
//
//   hide(): void {
//     if (this.bootstrap) {
//       this.bootstrap.hide();
//     } else {
//       this.element.setAttribute("style", "display: none;");
//     }
//   }
//
//   toggle(): void {
//     if (this.bootstrap) {
//       this.bootstrap.toggle();
//     } else {
//       const isHidden = this.element.style.display === "none";
//       this.element.style.display = isHidden ? "flex" : "none";
//     }
//   }
// }
//
// /**
//  * Confirm dialog helper
//  */
// export function confirm(message: string): Promise<boolean> {
//   return Promise.resolve(window.confirm(message));
// }
//
// /**
//  * Debounce function calls
//  */
// export function debounce<T extends (...args: any[]) => any>(
