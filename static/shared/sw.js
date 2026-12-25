/**
 * SciTeX Service Worker — Minimal PWA registration
 *
 * Enables "Add to Home Screen" standalone mode on iOS/Android.
 * Cache only public same-origin static assets. Private pages and API replies
 * must never survive logout or be replayed for another account.
 *
 * Also shows the notifications the Hub sends (apps/infra/push_app). They are
 * shown and opened, never stored.
 */

const CACHE_NAME = "scitex-public-static-v2";
const LEGACY_PRIVATE_CACHE = "scitex-v1";

// A standalone PWA has no reload button, so a gateway error page would strand the user.
const retryHtml = (title, detail) => `<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SciTeX</title><style>
body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
font-family:system-ui,sans-serif;background:#f7f6f3;color:#1a2a40;text-align:center}
@media (prefers-color-scheme:dark){body{background:#0e121a;color:#e6e9ef}}
p{margin:.4em 1em}button{margin-top:1em;padding:.6em 1.4em;font-size:16px;border:0;
border-radius:999px;background:#1a2a40;color:#fff}</style></head><body><div>
<p><strong>${title}</strong></p><p>${detail}</p>
<button onclick="location.reload()">Retry</button></div>
<script>setTimeout(function(){location.reload()},5000)</script></body></html>`;

const RESTARTING = ["SciTeX is restarting…", "再起動中です。自動で再接続します。"];
const NO_CONNECTION = ["No internet connection", "インターネットに接続できません。自動で再接続します。"];

/** *text*: what the user reads; a phone without a network is not our restart. */
function retryPage(text = RESTARTING) {
  return new Response(retryHtml(...text), {
    status: 503,
    headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" },
  });
}

function explicitlyPublic(policy) {
  // Extension values may contain commas or the word "public" inside quotes.
  let directive = "";
  let quoted = false;
  let escaped = false;
  for (const character of policy + ",") {
    if (character === "," && !quoted) {
      if (directive.trim().toLowerCase() === "public") return true;
      directive = "";
    } else {
      directive += character;
      if (escaped) escaped = false;
      else if (quoted && character === "\\") escaped = true;
      else if (character === '"') quoted = !quoted;
    }
  }
  return false;
}

self.addEventListener("install", (event) => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  // The old worker cached private responses, including no-store API replies.
  // Remove only that known legacy cache; other applications own their caches.
  event.waitUntil(caches.delete(LEGACY_PRIVATE_CACHE).then(() => clients.claim()));
});

/** A file named by its checksum: "app.46028dcc9354.svg", "/static/vite/main-C1Y-ErZ3.js". */
const NAMED_BY_CONTENT = /\.[0-9a-f]{12}\.[a-z0-9.]+$|^\/static\/vite\/.*-[\w-]{8}\.[a-z0-9]+$/;

/** A project as one ZIP: "/ada/leaf-study/archive.zip". */
const DOWNLOAD = /^\/[^/]+\/[^/]+\/archive\.zip$/;

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (
    request.method !== "GET" || url.origin !== self.location.origin ||
    request.headers.has("Authorization")
  ) return;
  // A download asked for with a link is a "page" request, too. Handed on by a
  // worker it is lost in some browsers (Safari), with no file and no message.
  if (DOWNLOAD.test(url.pathname)) return;
  const isPage = request.mode === "navigate";
  const isStatic = url.pathname.startsWith("/static/");
  const isEventStream = (request.headers.get("Accept") || "")
    .toLowerCase().includes("text/event-stream");
  // APIs, event streams, downloads and media use the browser's normal request
  // lifecycle. In particular, never retain a cloned live API response stream.
  if ((!isPage && !isStatic) || isEventStream) return;
  event.respondWith(
    // Any other static file may change under the same address: the server is asked
    // whether it did, however long the browser would have kept it.
    fetch(request, isStatic && !NAMED_BY_CONTENT.test(url.pathname) ? { cache: "no-cache" } : {})
      .then((response) => {
        if (isPage && response.status >= 502 && response.status <= 504) {
          return retryPage();
        }
        const policy = response.headers.get("Cache-Control") || "";
        const contentType = (response.headers.get("Content-Type") || "").toLowerCase();
        const vary = response.headers.get("Vary") || "";
        const finalURL = response.url ? new URL(response.url) : null;
        if (
          !isPage && response.status === 200 &&
          !response.redirected && finalURL?.origin === self.location.origin &&
          finalURL.pathname.startsWith("/static/") && explicitlyPublic(policy) &&
          !/no-store|private/i.test(policy) &&
          !contentType.includes("text/event-stream") &&
          !contentType.includes("text/html") &&
          !response.headers.has("Set-Cookie") &&
          !/(?:^|,)\s*(?:\*|cookie|authorization)\s*(?:,|$)/i.test(vary)
        ) {
          const clone = response.clone();
          event.waitUntil(
            caches.open(CACHE_NAME).then((cache) => cache.put(request, clone)).catch(() => {}),
          );
        }
        return response;
      })
      .catch(async () => {
        if (isPage) return retryPage(self.navigator?.onLine === false ? NO_CONNECTION : RESTARTING);
        const cache = await caches.open(CACHE_NAME);
        return (await cache.match(request)) || Response.error();
      }),
  );
});

/** The page a notification opens: a path on this site, or the start page. */
function pageOnThisSite(path) {
  const start = new URL("/", self.location.origin);
  if (typeof path !== "string" || !path.startsWith("/")) return start;
  const url = new URL(path, self.location.origin);
  return url.origin === self.location.origin ? url : start;
}

self.addEventListener("push", (event) => {
  let note = {};
  try {
    note = event.data?.json() ?? {};
  } catch {
    // Safari ends a subscription whose push shows nothing, so show the bare name.
  }
  const options = {
    body: String(note.body ?? ""),
    icon: "/static/shared/images/favicons/app-icon-padded-192.png?v=6",
    data: { url: pageOnThisSite(note.url).href },
  };
  // The same tag replaces the older notification; it must still be noticed.
  if (note.tag) Object.assign(options, { tag: String(note.tag), renotify: true });
  event.waitUntil(self.registration.showNotification(String(note.title || "SciTeX"), options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = new URL(event.notification.data?.url ?? "/", self.location.origin);
  event.waitUntil(
    (async () => {
      const windows = await clients.matchAll({ type: "window", includeUncontrolled: true });
      const open = windows.find((w) => {
        const url = new URL(w.url);
        return url.origin === target.origin && url.pathname === target.pathname;
      });
      if (!open) return clients.openWindow(target.href);
      await open.focus();
      // Load it again: what waits now is not on a page opened earlier. A window
      // this worker does not control refuses, and stays as it is.
      return open.navigate(target.href).catch(() => open);
    })(),
  );
});
