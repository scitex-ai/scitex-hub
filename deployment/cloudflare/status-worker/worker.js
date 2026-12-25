// status.scitex.ai — served entirely by Cloudflare, independent of the NAS.
//
// WHY A WORKER AND NOT THE NAS: a status page hosted on the thing it reports on
// is down exactly when it is needed. This runs at Cloudflare's edge, so it keeps
// answering when every SciTeX origin is unreachable — which is the whole point.
//
// TWO SOURCES, DELIBERATELY:
//   1. Outside-in probes, run here. They work even when the hub is dead, but can
//      only ever see "does the URL answer".
//   2. The hub's own status API, fetched from here. It carries the internals the
//      edge cannot see (containers, disk, queues). When the hub is down this
//      fetch fails, and its ABSENCE is itself reported rather than hidden — a
//      stale internal reading presented as current is worse than none.
// UPSTREAM_API is the JSON twin of /server-status/ — the same collector, the same
// deadline, the same three-valued UNKNOWNs. It is still fetched OPTIONALLY: the
// outside-in half of this page must keep rendering when the hub is unreachable,
// which is the incident this page exists for.
//
// TWO PAGES. `/` is for people who use SciTeX: is it up, and how reliable was each
// service. `/internal` has what `/server-status/` has, in full (operator,
// 2026-08-04: "減らさないでください"); nothing links to it.
// English by default, Japanese via ?lang=ja.

import { renderInternals } from "./internals.js";
import { T } from "./strings.js";
import { SERVICES, SHOWN, isExpected } from "./services.js";
import {
  publicHistory,
  publicIncidents,
  readHistory,
  record,
} from "./history.js";
import {
  AVAILABILITY_CSS,
  availability,
  renderIncidents,
  renderMethod,
  renderServices,
  serviceDays,
} from "./availability.js";

const UPSTREAM_API = "https://scitex.ai/api/status/";
const PROBE_TIMEOUT_MS = 8000;

// The hub bounds its OWN check pool at CHECK_DEADLINE_SECONDS = 8 s
// (apps/infra/public_app/views/status/server.py) and then answers with whatever
// finished, marking the rest UNKNOWN. That partial answer is the most valuable
// response this page can get — it is what an incident looks like.
//
// So our timeout MUST exceed the hub's deadline, or we hang up at 6 s on the
// very responses we exist to display and the page reports "hub did not answer"
// during every slow-check event. The gap is transport margin, not slack: the hub
// cannot exceed its own deadline by much, so a fetch still running past this
// point means genuinely wedged, which is when giving up is correct.
export const HUB_DEADLINE_MS = 8000;
export const UPSTREAM_TIMEOUT_MS = HUB_DEADLINE_MS + 4000;

const CACHE_SECONDS = 60;

function pickLang(request) {
  // English is the unconditional default; Japanese ONLY via an explicit ?lang=ja.
  //
  // Deliberately NOT negotiating on Accept-Language. This page is edge-cached, and
  // a response that varies by request header is cached per-variant only if the CDN
  // honours `Vary` — which is not reliable for HTML. Measured 2026-08-03: with
  // Accept-Language negotiation in place, a plain request carrying NO
  // Accept-Language was served `<html lang="ja">` from cache. A status page that
  // shows the wrong language to whoever happens to miss the cache is worse than
  // one that needs a query parameter, so the URL is the single source of truth.
  const q = (new URL(request.url).searchParams.get("lang") || "").toLowerCase();
  return q === "ja" ? "ja" : "en";
}

async function probe(target) {
  const started = Date.now();
  try {
    const response = await fetch(target.url, {
      method: "GET",
      redirect: "follow",
      signal: AbortSignal.timeout(PROBE_TIMEOUT_MS),
      cf: { cacheTtl: 0, cacheEverything: false },
    });
    return {
      ...target,
      up: isExpected(target, response.status, response.url),
      status: response.status,
      ms: Date.now() - started,
      error: null,
    };
  } catch (err) {
    return {
      ...target,
      up: false,
      status: 0,
      ms: Date.now() - started,
      // A fixed word: the message of the platform may name what is behind.
      error: err && err.name === "TimeoutError" ? "timeout" : "no answer",
    };
  }
}

// A check that was too slow is named in words, not by its function in the code.
function plainNames(upstream) {
  const data = upstream && upstream.status_data;
  if (!data || !Array.isArray(data.unknown_checks)) return upstream;
  return {
    ...upstream,
    status_data: {
      ...data,
      unknown_checks: data.unknown_checks.map((c) => ({ name: c.name || "a check" })),
    },
  };
}

async function fetchUpstream() {
  try {
    const r = await fetch(UPSTREAM_API, {
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
      cf: { cacheTtl: 0, cacheEverything: false },
    });
    if (!r.ok) return null;
    return plainNames(await r.json());
  } catch {
    return null;
  }
}

function esc(v) {
  return String(v).replace(
    /[&<>"']/g,
    (c) =>
      ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;",
      })[c],
  );
}

// One round of checks, shared by the request path and the cron recorder. They MUST
// measure the same thing: a history built from a different check than the state
// above it would let the page contradict itself.
async function runProbes() {
  return Promise.all(SERVICES.map(probe));
}

function headline(shown, t) {
  const down = shown.filter((r) => !r.up).length;
  if (down === 0) return [t.allUp, "ok"];
  return [down === shown.length ? t.allDown : t.someDown(down), "down"];
}

function mainPage(results, history, checkedAt, lang) {
  const t = T[lang];
  const shown = results.filter((r) => r.shown);
  const today = checkedAt.slice(0, 10);
  const [say, cls] = headline(shown, t);
  return shell(
    `<p class="headline ${cls}">${esc(say)}</p>
  ${renderServices(shown, history, t, lang, today)}
  ${renderMethod(history, t)}
  ${renderIncidents(history, SHOWN, t, lang)}`,
    checkedAt,
    lang,
  );
}

// For the people who run the site: every check with its answer, and the hub's own
// readings.
function internalPage(results, upstream, checkedAt, lang) {
  const t = T[lang];
  const rows = results
    .map(
      (r) => `
        <tr>
          <th scope="row"><a href="${esc(r.url)}" rel="noopener">${esc(r[lang])}</a><span>${esc(r.url.replace(/^https:\/\//, ""))}</span></th>
          <td class="state ${r.up ? "ok" : "down"}">${esc(r.up ? t.up : t.down)}</td>
          <td class="num">${r.status ? "HTTP " + r.status : esc(t.unreachable)}</td>
          <td class="num">${r.ms} ms</td>
        </tr>`,
    )
    .join("");
  return shell(
    `<table>
      <thead><tr>
        <th scope="col">${esc(t.colService)}</th><th scope="col">${esc(t.colState)}</th>
        <th scope="col">${esc(t.colResponse)}</th><th scope="col">${esc(t.colTime)}</th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table>
  ${renderInternals(upstream, t)}`,
    checkedAt,
    lang,
  );
}

function shell(body, checkedAt, lang) {
  const t = T[lang];
  const otherLang = lang === "ja" ? "en" : "ja";

  return `<!doctype html>
<html lang="${lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>${esc(t.title)}</title>
<style>
  :root{color-scheme:dark light;--bg:#0d1117;--fg:#e6edf3;--muted:#8b949e;--line:#30363d;
        --ok:#3fb950;--down:#f85149;--warn:#d29922}
  @media (prefers-color-scheme:light){:root{--bg:#fff;--fg:#1f2328;--muted:#59636e;--line:#d1d9e0;
        --ok:#1a7f37;--down:#cf222e;--warn:#bf8700}}
  *{box-sizing:border-box}
  body{margin:0;padding:2rem 1rem;background:var(--bg);color:var(--fg);
       font:16px/1.5 system-ui,-apple-system,"Segoe UI","Hiragino Sans","Noto Sans JP",sans-serif}
  main{max-width:48rem;margin:0 auto}
  .top{display:flex;justify-content:space-between;align-items:baseline;gap:1rem}
  h1{font-size:.95rem;font-weight:600;color:var(--muted);margin:0 0 .5rem}
  .top a{font-size:.8rem;color:var(--muted)}
  .headline{font-size:1.9rem;font-weight:700;margin:0 0 1.75rem}
  .headline.ok{color:var(--ok)}.headline.down{color:var(--down)}
  h2{font-size:.75rem;font-weight:600;color:var(--muted);letter-spacing:.06em;
     text-transform:uppercase;margin:1.75rem 0 .35rem}
  table{width:100%;border-collapse:collapse}
  th,td{text-align:left;padding:.8rem .6rem;border-bottom:1px solid var(--line);vertical-align:baseline}
  thead th{font-size:.75rem;font-weight:600;color:var(--muted)}
  tbody th{font-weight:600}
  tbody th a{color:var(--fg);text-decoration:none}
  tbody th a:hover{text-decoration:underline}
  tbody th span{display:block;font-weight:400;font-size:.78rem;color:var(--muted)}
  .state{font-size:1.05rem;font-weight:700;white-space:nowrap}
  .state.ok{color:var(--ok)}.state.down{color:var(--down)}.state.warn{color:var(--warn)}
  .num{color:var(--muted);font-size:.85rem;font-variant-numeric:tabular-nums;white-space:nowrap}
  .metric{font-size:1.05rem;font-weight:700;font-variant-numeric:tabular-nums;white-space:nowrap}
  .detail{color:var(--muted);font-size:.82rem;word-break:break-word}
  .detail span{display:block}
  .note{color:var(--muted);font-size:.85rem;margin:.5rem 0 0}
  .split{border:0;border-top:1px solid var(--line);margin:2.5rem 0 0}
  .banner{border:1px solid var(--warn);border-left-width:4px;border-radius:4px;
          padding:.75rem .9rem;margin:.75rem 0 0;font-size:.85rem}
  .banner ul{margin:.4rem 0 0;padding-left:1.1rem;color:var(--muted)}
  footer{margin-top:1.75rem;color:var(--muted);font-size:.8rem}
  footer p{margin:.35rem 0}
  @media (max-width:32rem){
    body{padding:1.25rem .75rem}.headline{font-size:1.5rem}
    th,td{padding:.65rem .3rem}.num:last-child{display:none}
  }
${AVAILABILITY_CSS}
</style>
</head>
<body>
<main>
  <div class="top">
    <h1>${esc(t.title)}</h1>
    <a href="?lang=${otherLang}">${esc(t.other)}</a>
  </div>
  ${body}
  <footer>
    <p>${esc(t.checked)} ${esc(checkedAt)} UTC · ${esc(t.recheck(CACHE_SECONDS))}</p>
    <p>${esc(t.edge)}</p>
  </footer>
</main>
</body>
</html>`;
}

export default {
  // Cron-driven recorder. This is the ONLY writer of the timeline.
  //
  // Recording here rather than on page views is deliberate: a traffic-driven
  // history records when someone looked, not when things broke, and its gaps sit
  // exactly where they matter — nobody visits a status page at 04:00 until
  // something is already wrong.
  //
  // A failure here must not be swallowed. If the probe round or the KV write
  // throws, the sample is simply missing, and a missing sample is rendered as
  // "not measured" rather than as uptime — so the page degrades to admitting
  // ignorance instead of inventing green.
  async scheduled(event, env, ctx) {
    ctx.waitUntil(
      (async () => {
        const done = await record(
          env,
          runProbes,
          new Date().toISOString(),
        );
        if (!done.written) console.error(`round not written: ${done.reason}`);
      })(),
    );
  },

  async fetch(request, env) {
    const url = new URL(request.url);
    const lang = pickLang(request);

    // Reads the store and nothing else: no check is run for it.
    if (/^\/api\/history\.json\/?$/.test(url.pathname)) {
      const now = new Date().toISOString().replace("T", " ").slice(0, 19);
      return new Response(
        JSON.stringify(publicHistory(await readHistory(env), now)),
        {
          headers: {
            "content-type": "application/json; charset=utf-8",
            "cache-control": `public, max-age=${CACHE_SECONDS}`,
            "access-control-allow-origin": "*",
          },
        },
      );
    }

    const api = /^\/api\/status\/?$/.test(url.pathname);
    const internal = /^\/internal\/?$/.test(url.pathname);

    const [results, upstream, history] = await Promise.all([
      runProbes(),
      api || internal ? fetchUpstream() : null,
      internal ? null : readHistory(env),
    ]);

    const checkedAt = new Date().toISOString().replace("T", " ").slice(0, 19);
    const today = checkedAt.slice(0, 10);
    // What people use decides, as on the page.
    const ok = results.filter((r) => r.shown).every((r) => r.up);

    if (api) {
      return new Response(
        JSON.stringify(
          {
            ok,
            checked_at: checkedAt,
            upstream_available: upstream !== null,
            services: results.filter((r) => r.shown).map(({ url: u, en, up, status, ms, error }) => ({
              name: en,
              url: u,
              up,
              status,
              ms,
              error,
            })),
            upstream,
            // What the page shows for each service. The days behind it are at
            // /api/history.json: whoever doubts a percentage can work it out again.
            availability:
              history.status === "ok"
                ? SHOWN.map((s) => ({
                    name: s.en,
                    url: s.url,
                    ...availability(serviceDays(history.state.days, s.url, today)),
                  }))
                : null,
            // The timeline, machine-readable. `history_status` is reported
            // alongside so a consumer can tell "no incidents recorded" from
            // "history could not be read" — collapsing those two into an empty
            // list would assert a clean record we do not have.
            history_status: history.status,
            incidents:
              history.status === "ok"
                ? publicIncidents(history.state.incidents)
                : null,
          },
          null,
          2,
        ),
        {
          headers: {
            "content-type": "application/json; charset=utf-8",
            "cache-control": `public, max-age=${CACHE_SECONDS}`,
            "access-control-allow-origin": "*",
          },
        },
      );
    }

    return new Response(
      internal
        ? internalPage(results, upstream, checkedAt, lang)
        : mainPage(results, history, checkedAt, lang),
      {
        // Always 200: a monitoring page that itself returns an error status is
        // indistinguishable from the page being broken.
        status: 200,
        headers: {
          "content-type": "text/html; charset=utf-8",
          "cache-control": `public, max-age=${CACHE_SECONDS}`,
          "x-content-type-options": "nosniff",
          "referrer-policy": "no-referrer",
        },
      },
    );
  },
};
