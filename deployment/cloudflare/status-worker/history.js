// The record of status.scitex.ai: reading, adding one round of checks, writing.
// What the page draws from it is in availability.js.
//
// WHY THIS FILE EXISTS: the operator asked for a status.claude.com-style
// timeline (2026-08-04, after a 21-minute outage): "タイムラインで出すのも
// よさそうですね". A timeline is history, and history needs state — which the
// rest of this Worker deliberately does not have.
//
// THE CONSTRAINT THIS AMENDS, and why the amendment is faithful to it:
// README.md said "No KV, no cron". That rule exists so the status page cannot
// die with the thing it reports on — one moving part is the maximum. Workers KV
// and Cron Triggers are Cloudflare-side, so the page still answers when every
// SciTeX origin is unreachable. The invariant being protected is "independent of
// the NAS", and it is untouched. What does change is that there are now two more
// things that can fail, so BOTH are treated as optional: a missing binding or an
// unreadable value degrades to a stated "no history", never to a blank section
// and never to a falsely green bar.
//
// SAMPLING IS CRON-DRIVEN, NOT TRAFFIC-DRIVEN. Recording on page views would
// make the timeline a record of when someone looked, not of when things broke —
// and the gaps would sit exactly where they matter, since nobody visits a status
// page at 04:00 until something is wrong. The cron fires every 5 minutes.
//
// WRITE BUDGET, stated because it is the reason for the shape of the store:
// Workers KV allows 1000 writes/day per namespace on the free plan. One write
// per cron at 5-minute cadence is 288/day, inside that with margin. That is why
// EVERYTHING lives under a single key rather than one key per day or per
// service: N keys per sample would multiply the write count by N and silently
// stop recording partway through the day, leaving a timeline that looks complete
// and is not.

import { CHECKED_FROM_THE_START, SHOWN } from "./services.js";

export const HISTORY_KEY = "history";
// The complete record as it was before the first round of today. One write a day.
export const PREVIOUS_KEY = "history-prev";
export const HISTORY_VERSION = 1;
export const SAMPLE_CRON = "*/5 * * * *";
export const SAMPLES_PER_DAY = 288; // 24h / 5min — the denominator for coverage
export const RETAIN_DAYS = 90; // status.claude.com shows 90; match it
// Incidents are kept as long as the days are. This number is only a limit for a
// record that went wrong; 50 of them once covered no more than two weeks.
export const RETAIN_INCIDENTS = 5000;

// A day is only rendered as fully-measured when we actually took (nearly) a full
// day of samples. Anything less is shown as partial, because a green bar built
// from three samples asserts a whole day of uptime we never observed.
export const COVERAGE_FULL = 0.9;

function emptyState() {
  return {
    v: HISTORY_VERSION,
    days: {},
    incidents: [],
    last: null,
    updated: null,
  };
}

// Read the store, tolerating every way it can be absent or wrong. Returns a
// three-valued result rather than a bare object: the caller must be able to tell
// "no binding" from "binding present, nothing recorded yet" from "corrupt",
// because those say different things to a reader of the page.
export async function readHistory(env, key = HISTORY_KEY) {
  const kv = env && env.HISTORY;
  if (!kv || typeof kv.get !== "function") {
    return { status: "unbound", state: emptyState() };
  }
  let raw;
  try {
    raw = await kv.get(key, { type: "json" });
  } catch (err) {
    return {
      status: "error",
      state: emptyState(),
      detail: String(err && err.message ? err.message : err).slice(0, 120),
    };
  }
  if (raw === null || raw === undefined) {
    return { status: "empty", state: emptyState() };
  }
  if (typeof raw !== "object" || raw.v !== HISTORY_VERSION) {
    // A schema we do not know how to read is NOT treated as "no incidents".
    // Same rule the internals section already follows: refuse and say so.
    return {
      status: "schema",
      state: emptyState(),
      detail: `v=${raw && raw.v}`,
    };
  }
  return {
    status: "ok",
    raw,
    state: {
      v: raw.v,
      days: raw.days && typeof raw.days === "object" ? raw.days : {},
      incidents: Array.isArray(raw.incidents) ? raw.incidents : [],
      last: raw.last && typeof raw.last === "object" ? raw.last : null,
      updated: typeof raw.updated === "string" ? raw.updated : null,
      strict_since: typeof raw.strict_since === "string" ? raw.strict_since : null,
    },
  };
}

function dayKey(iso) {
  return iso.slice(0, 10);
}

function pruneDays(days, todayKey) {
  // Keep RETAIN_DAYS worth, counted back from today rather than by object size,
  // so a gap in recording cannot push live days out of the window.
  const cutoff = new Date(`${todayKey}T00:00:00Z`);
  cutoff.setUTCDate(cutoff.getUTCDate() - (RETAIN_DAYS - 1));
  const oldest = cutoff.toISOString().slice(0, 10);
  const out = {};
  for (const [k, v] of Object.entries(days)) {
    if (k >= oldest) out[k] = v;
  }
  return out;
}

// A day recorded before each day said what it had checked: every address of that
// time was checked in every round.
function seenBefore(day) {
  return Object.fromEntries(CHECKED_FROM_THE_START.map((url) => [url, day.n]));
}

// How often an address was checked on a day, and how often it failed. An address
// that was not on the list yet was not checked: that is no uptime.
export function checksOf(day, url) {
  if (!day || !day.n) return { taken: 0, failed: 0 };
  const taken = (day.seen || seenBefore(day))[url] || 0;
  return { taken, failed: Math.min(taken, (day.down || {})[url] || 0) };
}

function recordIncident(state, scope, results, nowIso) {
  const downNow = results.filter((r) => !r.up);
  const at = state.incidents.findIndex(
    (i) => !i.end && (i.scope || "page") === scope,
  );
  if (downNow.length > 0 && at >= 0) {
    // Name every service it has touched. A second service failing meanwhile is
    // part of the same event, not a new one.
    const open = state.incidents[at];
    state.incidents[at] = {
      ...open,
      services: [...new Set([...open.services, ...downNow.map((r) => r.url)])],
      worst: Math.max(open.worst || 0, downNow.length),
      samples: (open.samples || 0) + 1,
      last_seen: nowIso,
    };
  } else if (downNow.length > 0) {
    state.incidents.unshift({
      start: nowIso,
      end: null,
      last_seen: nowIso,
      services: downNow.map((r) => r.url),
      worst: downNow.length,
      total: results.length,
      samples: 1,
      scope,
    });
  } else if (at >= 0 && results.length > 0) {
    // Closed at the first all-clear round. end is when we OBSERVED recovery,
    // which is never earlier than the real recovery: better to overstate an
    // outage by one interval than to quietly shorten it.
    state.incidents[at] = { ...state.incidents[at], end: nowIso };
  }
}

// Fold one probe round into the stored state. Pure: takes the previous state and
// the sample, returns the next state. Kept free of KV and of Date.now() so the
// self-check can drive it through a whole synthetic outage deterministically.
export function recordSample(prev, results, nowIso) {
  const state = {
    v: HISTORY_VERSION,
    days: { ...(prev.days || {}) },
    incidents: [...(prev.incidents || [])],
    last: prev.last || null,
    updated: nowIso,
    // From here on only the expected page counts as an answer (services.js).
    // Before, any answer below 500 did, also "not found".
    strict_since: prev.strict_since || nowIso,
  };

  const key = dayKey(nowIso);
  const old = state.days[key];
  const day = old
    ? { ...old, down: { ...old.down }, seen: { ...(old.seen || seenBefore(old)) } }
    : { n: 0, down: {}, seen: {} };
  day.n += 1;
  for (const r of results) {
    day.seen[r.url] = (day.seen[r.url] || 0) + 1;
    if (!r.up) day.down[r.url] = (day.down[r.url] || 0) + 1;
  }
  state.days[key] = day;
  state.days = pruneDays(state.days, key);

  // Two records, so that a tool nobody outside uses cannot make an outage of the
  // site look longer than it was. An incident that is open without a scope was
  // begun before there were two; it goes on as the one of the page.
  for (const [scope, some] of [
    ["page", results.filter((r) => r.shown !== false)],
    ["internal", results.filter((r) => r.shown === false)],
  ]) {
    recordIncident(state, scope, some, nowIso);
  }
  const oldest = new Date(nowIso);
  oldest.setUTCDate(oldest.getUTCDate() - RETAIN_DAYS);
  state.incidents = state.incidents
    .filter((i) => !i.end || i.end >= oldest.toISOString())
    .slice(0, RETAIN_INCIDENTS);
  state.last = Object.fromEntries(results.map((r) => [r.url, r.up]));
  return state;
}

// Why this round must NOT be written, or "" when it may be.
//
// Every write replaces the whole record. So a record that could not be read, or
// that came back shorter than it was, must never be the base of a write: that
// would put one round in the place of 90 days. A round left out shows as not
// measured; a lost record never comes back.
export function reasonNotToWrite(read, previous, todayKey) {
  if (read.status !== "ok" && read.status !== "empty") {
    return `the record cannot be read (${read.status})`;
  }
  if (previous.status !== "ok" && previous.status !== "empty") {
    return `the copy of the day before cannot be read (${previous.status})`;
  }
  // No record and no copy: the very first round.
  if (previous.status === "empty") return "";
  const kept = Object.keys(pruneDays(previous.state.days, todayKey));
  const lost = kept.filter((day) => !read.state.days[day]);
  if (lost.length === 0) return "";
  return `the record lacks ${lost.length} days that its copy has, first ${lost.sort()[0]}`;
}

// One round of the recorder: read, refuse or add, keep the copy, write. Returns
// what it did, for the log and the self-check.
export async function record(env, probe, nowIso) {
  const today = dayKey(nowIso);
  const [read, previous] = await Promise.all([
    readHistory(env, HISTORY_KEY),
    readHistory(env, PREVIOUS_KEY),
  ]);
  const reason = reasonNotToWrite(read, previous, today);
  if (reason) return { written: false, reason };

  // The first round of a day, or the first one with this version: keep the
  // record as it was read, whole. If that fails, this round is not written.
  const lastDay = read.state.updated ? dayKey(read.state.updated) : null;
  const copied =
    read.status === "ok" && (previous.status === "empty" || lastDay !== today);
  if (copied) await env.HISTORY.put(PREVIOUS_KEY, JSON.stringify(read.raw));

  const next = recordSample(read.state, await probe(), nowIso);
  await env.HISTORY.put(HISTORY_KEY, JSON.stringify(next));
  return { written: true, copied };
}

// The record for everybody: per day the number of rounds, and per address how
// often it was checked and how often it failed; and the incidents. The addresses are those of the page.
const ON_THE_PAGE = new Set(SHOWN.map((s) => s.url));

function onThePage(counts) {
  return Object.fromEntries(
    Object.entries(counts || {}).filter(([url]) => ON_THE_PAGE.has(url)),
  );
}

// The incidents that touched a service on the page, naming only those services.
// `at_most` marks an old one that was joined with a tool that is not on the page:
// its length is then the most it can have been.
export function publicIncidents(incidents) {
  return (incidents || [])
    .filter((i) => i.scope !== "internal")
    .map((i) => {
      const services = (i.services || []).filter((url) => ON_THE_PAGE.has(url));
      return {
        start: i.start,
        end: i.end,
        last_seen: i.last_seen,
        samples: i.samples,
        services,
        at_most: !i.scope && i.samples !== 1 && services.length < i.services.length,
      };
    })
    .filter((i) => i.services.length > 0);
}

export function publicHistory(read, checkedAt) {
  const ok = read.status === "ok";
  return {
    schema: "scitex-hub.status-history/1",
    checked_at: checkedAt,
    // Tells "nothing happened" from "could not be read".
    history_status: read.status,
    updated: ok ? read.state.updated : null,
    minutes_between_checks: (24 * 60) / SAMPLES_PER_DAY,
    days: ok
      ? Object.fromEntries(
          Object.entries(read.state.days)
            .sort(([a], [b]) => (a < b ? -1 : 1))
            .map(([day, d]) => [
              day,
              {
                checks: d.n,
                checked: onThePage(d.seen || seenBefore(d)),
                failed: onThePage(d.down),
              },
            ]),
        )
      : null,
    incidents: ok ? publicIncidents(read.state.incidents) : null,
  };
}
