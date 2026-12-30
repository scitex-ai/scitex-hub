/**
 * Global: Route Enter to action buttons while preserving explicit HTML methods.
 *
 * 1. Guard legacy implicit-method forms; explicit GET/POST/DIALOG retain native behavior.
 * 2. Enter key in any input → find & click the nearest action button with visual feedback;
 *    an input without such a button keeps its own Enter.
 *
 * Extracted from global_body_scripts.html inline <script>.
 */

// 1. Preserve declared native methods; JS form owners may still cancel them.
document.addEventListener(
  "submit",
  (e: Event) => {
    const form = e.target as HTMLFormElement;
    if (form.tagName !== "FORM") return;
    const method = (form.getAttribute("method") || "").toLowerCase();
    // "dialog" closes the <dialog> the form is in: a question's buttons.
    if (["post", "get", "dialog"].includes(method)) return;
    e.preventDefault();
  },
  true,
);

// 2. Enter key → find & click nearest action button
document.addEventListener(
  "keydown",
  (e: KeyboardEvent) => {
    if (e.key !== "Enter") return;
    const el = e.target as HTMLElement;
    if (!el || (el.tagName !== "INPUT" && el.tagName !== "SELECT")) return;
    if (el.tagName === "TEXTAREA") return;

    // Find action button: same wrapper first, then form-level submit/primary button
    let btn: HTMLButtonElement | null = null;
    const wrapper = el.closest(".input-wrapper, .input-group");
    if (wrapper) {
      btn = wrapper.querySelector(
        'button[type="submit"], button.btn-build, button.btn-primary, button.search-btn',
      );
    }
    if (!btn) {
      const form = el.closest("form");
      if (form) {
        btn =
          form.querySelector('button[type="submit"]') ||
          form.querySelector(
            "button.btn-build, button.btn-primary, button.search-btn",
          );
      }
    }
    // No button to press: Enter belongs to the page (the header search opens its
    // highlighted result) or to the browser (a form without a button submits).
    if (!btn) return;
    e.preventDefault();

    // Visual feedback
    btn.classList.remove("btn--enter-pressed");
    void btn.offsetWidth; // Force reflow to restart animation
    btn.classList.add("btn--enter-pressed");
    btn.addEventListener("animationend", function handler() {
      btn!.classList.remove("btn--enter-pressed");
      btn!.removeEventListener("animationend", handler);
    });

    btn.click();
  },
  true,
);
