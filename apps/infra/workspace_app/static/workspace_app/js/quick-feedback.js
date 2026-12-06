(() => {
  const dialog = document.getElementById("quick-feedback");
  if (!dialog || typeof dialog.showModal !== "function") return;

  const form = dialog.querySelector("form");
  const trigger = document.querySelector(".workspace-feedback-trigger");
  const message = form.elements.message;
  const send = form.querySelector('[type="submit"]');
  const error = form.querySelector('[role="alert"]');
  const status = document.querySelector(".quick-feedback-status");
  const storageKey = `workspace-feedback-recent:${form.dataset.userId}`;
  const page = form.dataset.pageName;
  let events = [];
  let statusTimer;

  try {
    events = JSON.parse(sessionStorage.getItem(storageKey) || "[]");
    if (!Array.isArray(events)) events = [];
  } catch {
    // The current page still works when browser storage is disabled.
  }

  function recentEvents(now) {
    return events.filter((entry) => entry && entry.at >= now - 120_000).slice(-8);
  }

  function record(kind) {
    const now = Date.now();
    events = recentEvents(now).concat({ kind, page, at: now }).slice(-8);
    try {
      sessionStorage.setItem(storageKey, JSON.stringify(events));
    } catch {
      // Keep this tab's current-page events in memory.
    }
  }

  record("page");
  window.addEventListener("error", (event) => {
    if (event instanceof ErrorEvent) record("script_error");
  });
  window.addEventListener("unhandledrejection", () => record("script_error"));
  // The load-error banner reports once per page view what the two listeners
  // above cannot see: a missing script entry, a failed CDN file, a dead click.
  window.addEventListener("stx:load-error", () => record("script_error"));
  if (window.PerformanceObserver?.supportedEntryTypes?.includes("resource")) {
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        if (entry.responseStatus >= 400 && new URL(entry.name).origin === location.origin) {
          record("request_error");
        }
      }
    }).observe({ type: "resource", buffered: true });
  }

  trigger.addEventListener("click", (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    dialog.showModal();
    message.focus();
  });
  form.querySelector("[data-close]").addEventListener("click", () => dialog.close());
  message.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
      event.preventDefault();
      if (!send.disabled) form.requestSubmit();
    }
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (send.disabled) return;
    const data = new FormData(form);
    if (form.elements.include_activity.checked) {
      const now = Date.now();
      const activity = recentEvents(now).map(({ kind, page: route, at }) => ({
        kind,
        page: route,
        seconds_ago: Math.floor((now - at) / 1000),
      }));
      data.set("recent_activity", JSON.stringify(activity));
    }
    send.disabled = true;
    message.readOnly = true;
    error.textContent = "";
    try {
      const response = await fetch(form.action, {
        method: "POST",
        headers: { Accept: "application/json" },
        body: data,
        redirect: "error",
      });
      if (response.status !== 201) throw new Error();
      form.reset();
      dialog.close();
      status.textContent = form.dataset.savedMessage;
      clearTimeout(statusTimer);
      statusTimer = setTimeout(() => { status.textContent = ""; }, 4500);
    } catch {
      error.textContent = form.dataset.errorMessage;
    } finally {
      message.readOnly = false;
      send.disabled = false;
    }
  });
})();
