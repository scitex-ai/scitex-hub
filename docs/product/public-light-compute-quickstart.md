# Public light compute: curl and agent quickstart

SciTeX Cloud lets anyone — a person with `curl` or an AI agent with no account — run light
computations over the API: statistical tests, figures from a declarative spec, and (with any API key)
PDF compilation. These calls are free to the caller. SciTeX books them to an internal promotion
budget. Paying accounts get priority: `paid` > `member` > `public`.

**Who can do what**

- **No key (anonymous):** light operations only (the table below), with a small allowance per IP
  address: 30 calls a minute and 1000 a day by default. IPv6 addresses count per /64. Each
  deployment sets these numbers.
- **Anything more needs an account and an API key.** That covers PDF compilation, larger inputs,
  more calls, and project storage. Sign up, verify your email, then create a key at
  `$BASE/accounts/settings/api-keys/`. Send it as `Authorization: Bearer <key>`; an MCP client sends
  it as an HTTP header.
- **Free credits belong to the verified account, not to the key.** All of an account's keys draw on
  the same monthly free credit. Light calls are never charged against it.

Contract: scitex-sdk `docs/design/api-contract-v1/06-public-light.md` (§12). Configuration:
`config/settings/settings_api_tier.py`.

Base URL: `https://scitex.ai` (production) or the dev server you were given. Every response carries
`X-Request-Id` and `SciTeX-Priority-Class`. Every error is `application/problem+json` with a stable
`code`.

## 1. What is public, and under which limits

```bash
curl -s "$BASE/api/v1/stats/tests?limit=50"                 # test catalogue (no key)
curl -s "$BASE/api/v1/stats/tests/ttest_ind"                # one test: its arguments
```

| Operation | Anonymous | Limits (public class) |
|---|---|---|
| `stats.tests.list` / `.get` / `.recommend` | yes | 256 KiB request, 1 CPU-s, 5 s |
| `stats.tests.run`, `stats.descriptives.run`, `stats.effect-sizes.run`, `stats.power-analyses.run`, `stats.corrections.run` | yes | ≤ 100 000 values, 2 CPU-s, 10 s |
| `stats.bootstrap-cis.run` | yes | ≤ 100 000 values, `n_resamples` ≤ 10 000, 30 s |
| `figrecipe.figures.render` | yes | ≤ 100 000 points, ≤ 12 panels, 20 s, image ≤ 5 MB |
| `writer.compiles.create` / `.get`, `writer.jobs.get` | **any API key** | bundle ≤ 15 MB / 200 files, 120 s, PDF ≤ 50 pages, no shell escape, no network |

An API key (any key) lifts the public limits to the member limits. Anonymous callers are rate-limited
per IP: 30 a minute and 1000 a day by default. The deploy settings `SCITEX_HUB_API_ANON_PER_MINUTE` and
`SCITEX_HUB_API_ANON_PER_DAY` change these, and there are member and paid equivalents. A 429 carries
`Retry-After`. A refused anonymous call says where to create a key.

## 2. Run a statistical test

```bash
curl -s -X POST "$BASE/api/v1/stats/tests/ttest_ind/run" \
  -H 'Content-Type: application/json' \
  -d '{"data": [5.1, 4.9, 5.6, 5.8, 6.0], "data2": [6.3, 6.9, 7.1, 6.6, 7.4]}'
```

`{"data": {...}}` holds the statistic, p-value, effect size, descriptives and an APA-formatted line.
Non-finite numbers come back as `null`. Not sure which test applies? Ask:

```bash
curl -s -X POST "$BASE/api/v1/stats/tests/recommend" \
  -H 'Content-Type: application/json' \
  -d '{"data": [[5.1, 4.9, 5.6], [6.3, 6.9, 7.1]]}'
```

## 3. Render a figure from a declarative spec

No code runs on the server: the spec is data, checked key by key, with inline arrays only (no file
paths, no style files, no arbitrary matplotlib keywords).

```bash
curl -s -X POST "$BASE/api/v1/figrecipe/figures/render" \
  -H 'Content-Type: application/json' \
  -d '{"format": "png", "dpi": 200, "spec": {
        "figure": {"width_mm": 80, "height_mm": 60},
        "plots": [{"type": "plot", "x": [0, 1, 2, 3], "y": [0, 1, 4, 9], "label": "y = x^2"}],
        "xlabel": "x", "ylabel": "y", "legend": true}}' \
  | python3 -c 'import sys, json, base64; d = json.load(sys.stdin)["data"]; open("fig.png", "wb").write(base64.b64decode(d["content_base64"]))'
```

## 4. Compile a PDF (any API key)

Create a key at `/accounts/api-keys/` (a key with scope `writer:compiles:write`, or `*`). Then:

```bash
B64=$(base64 -w0 main.tex)
curl -s -X POST "$BASE/api/v1/writer/compiles" \
  -H "Authorization: Bearer $SCITEX_API_KEY" -H 'Content-Type: application/json' \
  -H "Idempotency-Key: $(uuidgen)" \
  -d "{\"main\": \"main.tex\", \"files\": [{\"path\": \"main.tex\", \"content_base64\": \"$B64\"}]}"
# -> 202 {"job": {"id": "...", "state": "queued", "links": {"self": "/api/v1/writer/jobs/..."}}}

curl -s "$BASE/api/v1/writer/jobs/$JOB_ID" -H "Authorization: Bearer $SCITEX_API_KEY"
# when state == succeeded: result.compile_id
curl -s "$BASE/api/v1/writer/compiles/$COMPILE_ID" -H "Authorization: Bearer $SCITEX_API_KEY" \
  | python3 -c 'import sys, json, base64; open("out.pdf", "wb").write(base64.b64decode(json.load(sys.stdin)["data"]["pdf_base64"]))'
```

Outputs are kept 24 h. Over a limit, the job ends `failed` with `writer.limits_exceeded` naming the
limit.

## 5. From an agent (MCP)

The same operations are MCP tools named `<package>_<resource>_<verb>` (`stats_tests_run`,
`figrecipe_figures_render`, `writer_compiles_create`, `writer_jobs_get`) on the hosted MCP endpoint
`$BASE/api/v1/mcp` (`$BASE/api/v1/mcp/few` lists a few tools and finds the others with
`find_tools`). An agent without a key sees the public tools; with a key, the tools its scopes
grant.

## Errors you may see

| Status, `code` | Meaning |
|---|---|
| 401 `api.key_required` | the operation is free with any key, but not anonymous |
| 402 `host.insufficient_credit` | a metered (non-public) call and no credit left; `link` points to Billing |
| 413 `api.request_too_large`, `*.too_many_values`, `*.limits_exceeded` | over the public profile; a key lifts it |
| 429 `api.rate_limited` | slow down; see `Retry-After` |
| 503 `api.capacity_deferred`, `writer.compile_unavailable` | pool full or worker down; retry after `Retry-After` |
