# status.scitex.ai — Cloudflare Worker

Public status page for SciTeX, served at <https://status.scitex.ai/>.

## Why this does not live on the NAS

A status page hosted on the machine it reports on is unreachable exactly when it
is needed. `status.scitex.ai` therefore runs as a Cloudflare Worker at the edge:
it keeps answering when every SciTeX origin is down, which is the entire point of
having it.

This was an explicit operator decision (2026-08-03): *"scitex.ai が止まると全部
止まるというのは良くない"*, and *"できるだけシンプルに、安定性が一番です"*.

The same reasoning is why `https://scitex.ai/server-status/` is **not** a
substitute — that page is served by the Django app on the NAS, so it dies with
the thing it monitors.

## Design constraints, and why each one is here

- **No build step, no dependencies.** Probes run per request and are edge-cached
  for 60 s. Every added component is another thing that can fail silently and
  make the status page lie, so each one has to earn its place.
  - **AMENDED 2026-08-05.** This bullet used to read "No KV, no cron". The
    operator asked for a status.claude.com-style timeline, and history cannot be
    served from a stateless Worker — so the page now uses **Workers KV** (one
    key) and **one cron trigger** (every 5 min). The rule this amends was never
    "no state"; it was *the status page must not die with the thing it reports
    on*. Both additions are Cloudflare-side, so that invariant is untouched: the
    page still answers when every SciTeX origin is unreachable.
  - What the extra parts buy, and what they cost: they can now fail
    independently, so both are **optional**. A missing binding, an unreadable
    value, or an unknown schema each degrade to a stated message — never to a
    blank section, and never to a green bar for a day nobody measured.
- **One row for each service people use**, with a strip of 90 days and one
  percentage. There is no number for "everything": one inner tool that was down for
  weeks once made the whole site read 31 %.
- **No number is prettier than the data.** The percentage is the share of successful
  checks over all checks taken, rounded down. A day without a check is grey and
  counts neither way. A service that is added counts from its first check.
- **English by default; Japanese only via an explicit `?lang=ja`.** Deliberately
  NOT negotiated from `Accept-Language`: this page is edge-cached, and a response
  varying by request header is cached per-variant only if the CDN honours `Vary`,
  which is not reliable for HTML. Measured 2026-08-03 — with negotiation in place,
  a request carrying no `Accept-Language` was served `<html lang="ja">` from cache.
  A status page showing the wrong language to whoever misses the cache is worse
  than one needing a query parameter, so the URL is the single source of truth.
- **Declared service list, filled by checks.** A failing check renders its row as
  down; it never removes the row. A service that vanishes from the table would
  make the page read as "no problems", which is the one failure mode a status
  page must not have.
- **Always HTTP 200**, including when services are down. A monitoring page that
  itself returns an error status is indistinguishable from a broken page.
- **Only the expected page is up** (`isExpected` in `services.js`): 200, at the
  service's own site, after redirects. So the start page may lead on and an app may
  lead to the sign-in, but "not found" is down. Until that rule came, any answer
  below 500 counted; the page says since when.

## Layout

| Path | Purpose |
|------|---------|
| `worker.js` | Entry module: probes, page shell, translations. `export default { fetch }`. |
| `internals.js` | Renders the hub-reported half of the page from `/api/status/`. |
| `services.js` | The addresses, the answer each one owes, and whether it is on the page. |
| `history.js` | The record: reads it, adds a round, writes it. |
| `availability.js` | Draws the strips, percentages and incidents from the record. |
| `selftest.mjs` | Renders a fixture and fails if a section or value stops appearing. |
| `deploy.sh` | Runs the self-check, uploads both modules, ensures the route. Idempotent. |

Two modules, still **no build step**: `deploy.sh` sends each file as its own
multipart part in one `PUT` and Cloudflare resolves `./internals.js` from the
part filenames. No bundler, no dependencies, nothing to install.

## Endpoints

| Path | Returns |
|------|---------|
| `/` | The page for people who use SciTeX. |
| `/internal` | Every check, and the hub's own readings. Not linked anywhere. |
| `/api/status` | JSON: `{ok, checked_at, services[]}`, CORS-open. |
| `/api/history.json` | JSON: the record of the services on the page. Per day the checks and failures per address, and the incidents. CORS-open, reads only. |

`/api/status` doubles as the independence check: it is a path only the Worker can
serve, so a valid JSON response proves the page is not coming from the NAS. It
also reports `upstream_available`, i.e. whether the hub's own status API answered.

## Internal metrics

`UPSTREAM_API` (`https://scitex.ai/api/status/`) is the JSON twin of
`/server-status/` — the *same* collector, the same 8 s deadline, the same
three-valued UNKNOWNs. It is served by
`apps/infra/public_app/views/status/api/aggregate.py`.

The information set matches `/server-status/` **in full** — operator, 2026-08-04:
*"こちらと同じ情報を見やすくお願いしますね！！！！減らさないでください！！！！
書き方、見せ方は工夫してもらって結構ですが。"* Presentation is ours to design
(tables here, charts there); the content is not to be reduced. `selftest.mjs`
enforces that mechanically: it fails the deploy if a section stops rendering.

It is still fetched **optionally**. The outside-in half of the page must keep
rendering when the hub is unreachable — that is the incident this page exists for
— so a missing upstream is reported, never hidden. Three degradations, each
stated on the page rather than shown as blank:

| Situation | What the page says |
|-----------|--------------------|
| Hub did not answer | Internal metrics unavailable; outside checks unaffected |
| Answered in an unknown schema | Refuses to render, and names the schema it saw |
| Answered, some checks timed out | Renders the rest; names the timed-out checks as UNKNOWN |

**Exposure is unchanged by construction.** The payload is the same `status_data`
the `/server-status/` template already renders, built from the same
`_CHECK_PLACEMENTS` registry — and `/server-status/` is itself public and
unauthenticated. Checks outside that registry (`check_citation_graph`,
`check_user_data_permissions`) are called by neither the page nor the API.

## The record, and how it is kept safe

The whole record is one value in Workers KV, under `history`. Every round reads it,
adds one check and writes all of it back, so a write on the basis of a bad read
would put one check in the place of 90 days. `record()` in `history.js` therefore
writes nothing when

- the record or its copy cannot be read, or has an unknown format,
- the record is missing although its copy is there,
- the record lacks a day that its copy has.

The copy is `history-prev`: the complete record as it was before the first round of
the day. It costs one write a day; together 289 of the 1000 of the free plan. A
round that is left out shows as not measured, and the reason stands in the
Worker's log (`round not written: ...`).

If the record is damaged, the recorder stops by itself and waits for a person: put
the value of `history-prev` back under `history` (Cloudflare dashboard, KV). 
`https://status.scitex.ai/api/history.json` is a copy of the services on the page only;
the tools beside them are in the store and in `history-prev`.

## Deploying

```bash
./deploy.sh          # dry run: runs the self-check, shows what would be uploaded
./deploy.sh --apply  # self-check, save the running version, upload, ensure route, verify live
./deploy.sh --back VERSION_ID  # put a version back; --apply prints the id of the one it replaced
```

The self-check runs in **both** modes and aborts the deploy on failure. Run it
alone while editing:

```bash
node selftest.mjs
```

Credentials come from the operator's shell secret files; `deploy.sh` sources them
and never echoes their values. See the script header for the exact paths.

## Gotcha that cost a deploy

Cloudflare resolves module names from the multipart part's **filename**, not the
form field name. `curl -F "worker.js=@some-other-name.js"` uploads a part whose
filename is `some-other-name.js` and fails with
`Uncaught Error: No such module: worker.js`. Pass `;filename=worker.js`
explicitly — `deploy.sh` does.

## Adding a service

Append to `SERVICES` in `services.js` and redeploy. Keep the list short: this page
answers "is SciTeX up", not "what is every component doing".

## Why CrossRef is not listed

CrossRef Local has no public hostname **by design**. It runs in-process inside
django in `db` mode — the settings read the CrossRef mirror file at
`/data/crossref/crossref.db` directly — so there is no HTTP service to probe, and
`/server-status/` reporting it HEALTHY is correct.

`crossref.scitex.ai` existed anyway, pointing at `http://crossref:3333`. Two
things were wrong with it: no `crossref` container was ever declared by the live
compose (`deployment/docker/docker_prod/docker-compose.yml`; it is declared only
in the dormant `docker-compose.prod.yml`), and django expects port **31291**, not
3333. The hostname returned 502 from the day it was created. DNS record and
ingress rule were removed on 2026-08-03 rather than left as a permanently-red row.

OpenAlex is the opposite case: the container was running and healthy on 31292 with
no hostname at all, so `openalex.scitex.ai` was published.

## Related

- The stale `status.sctiex.ai` ingress rule (note the typo) was removed at the same
  time. It never had a DNS record, and the Worker route matches ahead of the tunnel
  regardless.
- Two prod compose files have drifted; the dormant one is a copy source that
  silently diverges. Card:
  `hub-two-prod-compose-files-drift-crossref-never-deployed-20260803`.
