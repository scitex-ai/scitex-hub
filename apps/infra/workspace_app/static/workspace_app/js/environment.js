// Workspace page: while the environment is starting, poll its status and
// reload once it is running or stopped, so the buttons match the state.
(function () {
  "use strict";
  var page = document.querySelector(".env-page");
  if (!page || page.dataset.state !== "starting") {
    return;
  }
  var url = page.dataset.statusUrl;
  var tries = 0;
  function poll() {
    tries += 1;
    fetch(url, { credentials: "same-origin" })
      .then(function (r) {
        return r.json();
      })
      .then(function (body) {
        if (body.status && body.status !== "starting") {
          window.location.reload();
        } else if (tries < 90) {
          window.setTimeout(poll, 2000);
        }
      })
      .catch(function () {
        if (tries < 90) {
          window.setTimeout(poll, 4000);
        }
      });
  }
  window.setTimeout(poll, 2000);
})();
