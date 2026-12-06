/*
 * Copy feedback shared by the tool pages (loaded by _tool_assets.html).
 *
 * Each tool keeps its own copy code. This helper only reports the outcome the
 * same way everywhere: the button that started the copy gets .is-copied (a
 * green check, see tool-page.css) for 1.5 s, and a polite live region says
 * "Copied" or "Copy failed" for screen readers. Nothing is sent or stored.
 */
(function () {
  "use strict";

  var clip = navigator.clipboard;
  if (!clip || typeof clip.writeText !== "function") return;

  var lastButton = null;
  var lastAt = 0;
  var live = null;

  document.addEventListener(
    "click",
    function (e) {
      var target = e.target instanceof Element ? e.target : null;
      var button = target && target.closest("button, [role='button'], a");
      if (button) {
        lastButton = button;
        lastAt = Date.now();
      }
    },
    true,
  );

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

  function report(ok) {
    var button = Date.now() - lastAt < 3000 ? lastButton : null;
    announce(ok ? "Copied" : "Copy failed");
    if (!button) return;
    button.classList.remove("is-copied");
    if (!ok) return;
    button.classList.add("is-copied");
    window.clearTimeout(button._stxCopiedTimer);
    button._stxCopiedTimer = window.setTimeout(function () {
      button.classList.remove("is-copied");
    }, 1500);
  }

  var writeText = clip.writeText.bind(clip);
  clip.writeText = function (text) {
    return writeText(text).then(
      function (value) {
        report(true);
        return value;
      },
      function (error) {
        report(false);
        throw error;
      },
    );
  };
})();
