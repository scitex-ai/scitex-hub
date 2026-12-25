/*
 * One copy helper for every tool page (loaded by _tool_assets.html).
 *
 *   window.stxCopy(text, button) -> Promise<boolean>
 *
 * Copies the text and tells the truth about it: the button reads "Copied"
 * (green check, .is-copied) or "Copy failed" (.is-copy-failed) for 1.5 s,
 * then its own label comes back; a polite live region says the same for
 * screen readers. It never throws, so a refused clipboard can no longer show
 * "Copied" or leave an unhandled rejection behind. Pages that also have a
 * status line use the returned boolean. Nothing is sent or stored.
 */
(function () {
  "use strict";

  var FEEDBACK_MS = 1500;
  var live = null;

  function announce(text) {
    if (!live) {
      live = document.createElement("div");
      live.setAttribute("role", "status");
      live.setAttribute("aria-live", "polite");
      live.style.cssText =
        "position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap";
      document.body.appendChild(live);
    }
    live.textContent = "";
    window.setTimeout(function () {
      live.textContent = text;
    }, 30);
  }

  function show(button, ok) {
    if (!button) return;
    // Remember the real label once, so quick repeat clicks never "restore" a
    // previous "Copied".
    if (button.dataset.stxLabel === undefined) button.dataset.stxLabel = button.textContent;
    button.classList.remove("is-copied", "is-copy-failed");
    button.classList.add(ok ? "is-copied" : "is-copy-failed");
    button.textContent = ok ? "Copied" : "Copy failed";
    window.clearTimeout(button._stxCopyTimer);
    button._stxCopyTimer = window.setTimeout(function () {
      button.classList.remove("is-copied", "is-copy-failed");
      button.textContent = button.dataset.stxLabel;
    }, FEEDBACK_MS);
  }

  window.stxCopy = function (text, button) {
    var clip = navigator.clipboard;
    var attempt =
      clip && typeof clip.writeText === "function"
        ? Promise.resolve().then(function () {
            return clip.writeText(String(text == null ? "" : text));
          })
        : Promise.reject(new Error("no clipboard"));
    return attempt.then(
      function () {
        show(button, true);
        announce("Copied");
        return true;
      },
      function () {
        show(button, false);
        announce("Copy failed");
        return false;
      },
    );
  };
})();
