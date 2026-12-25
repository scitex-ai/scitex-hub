// Workspace page: while the environment is starting (or resuming: waiting for
// the previous session to shut down), poll its status and reload once it is
// running or stopped, so the buttons match the state.
(function () {
  "use strict";
  var page = document.querySelector(".env-page");
  var waiting = ["starting", "resuming"];
  if (!page || waiting.indexOf(page.dataset.state) < 0) {
    return;
  }
  // A resume can wait minutes for the previous session; keep polling ~10 min.
  var maxTries = 300;
  var url = page.dataset.statusUrl;
  var tries = 0;
  function poll() {
    tries += 1;
    fetch(url, { credentials: "same-origin" })
      .then(function (r) {
        return r.json();
      })
      .then(function (body) {
        if (body.status && body.status !== page.dataset.state) {
          window.location.reload();
        } else if (tries < maxTries) {
          window.setTimeout(poll, 2000);
        }
      })
      .catch(function () {
        if (tries < maxTries) {
          window.setTimeout(poll, 4000);
        }
      });
  }
  window.setTimeout(poll, 2000);
})();
