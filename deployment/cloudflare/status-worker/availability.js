// status.scitex.ai: the availability of each service, and the incidents, drawn
// from the stored days. Reads the store's state, never changes it.
//
// NO NUMBER MAY BE PRETTIER THAN THE DATA:
// - a percentage is the share of successful checks, over every check taken, and
//   it is rounded DOWN: 99.999 % reads 99.99 %, and 100 % means no failed check;
// - a day without a check is grey and counts neither way, and the number of such
//   days stands beside the percentage;
// - a service that was added later has no percentage for the days before.

import {
  COVERAGE_FULL,
  RETAIN_DAYS,
  SAMPLES_PER_DAY,
  checksOf,
} from "./history.js";

// From this share of failed checks on, a day is red. Below it is amber.
export const BAD_DAY = 0.05;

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

// Rounded down, so that no failed check disappears in the rounding.
export function percent(ok, total) {
  if (!total) return null;
  return (Math.floor((ok / total) * 10000 + 1e-9) / 100).toFixed(2);
}

// The days of one service, oldest first, INCLUDING those without a record: a
// strip that leaves them out reads as continuous coverage.
export function serviceDays(days, url, todayKey, span = RETAIN_DAYS) {
  const out = [];
  const cursor = new Date(`${todayKey}T00:00:00Z`);
  cursor.setUTCDate(cursor.getUTCDate() - (span - 1));
  for (let i = 0; i < span; i++) {
    const date = cursor.toISOString().slice(0, 10);
    const { taken, failed } = checksOf(days[date], url);
    let state = "ok";
    if (!taken) state = "nodata";
    else if (failed / taken >= BAD_DAY) state = "bad";
    else if (failed > 0) state = "some";
    out.push({
      date,
      state,
      taken,
      failed,
      short: taken > 0 && taken < SAMPLES_PER_DAY * COVERAGE_FULL,
    });
    cursor.setUTCDate(cursor.getUTCDate() + 1);
  }
  return out;
}

export function availability(strip) {
  const taken = strip.reduce((a, d) => a + d.taken, 0);
  const failed = strip.reduce((a, d) => a + d.failed, 0);
  return {
    taken,
    failed,
    percent: percent(taken - failed, taken),
    measured: strip.filter((d) => d.taken > 0).length,
  };
}

// Why there is no history to draw, or "" when there is one.
export function missingHistory(read, t) {
  const say = {
    unbound: t.timelineUnbound,
    error: t.timelineError,
    schema: t.timelineSchema,
    empty: t.timelineEmpty,
  }[read.status];
  if (!say) return "";
  return `<p class="note">${esc(say)}${read.detail ? ` (${esc(read.detail)})` : ""}</p>`;
}

function strip(days, t) {
  const bars = days
    .map((d) => {
      const label = d.taken
        ? `${d.date}: ${percent(d.taken - d.failed, d.taken)}% · ${t.failedOf(d.failed, d.taken)}`
        : `${d.date}: ${t.noData}`;
      return `<i class="${d.state}${d.short ? " short" : ""}" title="${esc(label)}"></i>`;
    })
    .join("");
  return `<div class="strip" role="img" aria-label="${esc(t.stripAria)}">${bars}</div>`;
}

export function renderServices(results, read, t, lang, todayKey) {
  const days = read.status === "ok" ? read.state.days : null;
  const rows = results.map((r) => {
    let history = "";
    if (days) {
      const all = serviceDays(days, r.url, todayKey);
      const sum = availability(all);
      const missing = all.length - sum.measured;
      history = `${strip(all, t)}
        <p class="span"><span>${esc(t.daysAgo(all.length))}</span>
          <b>${sum.percent === null ? esc(t.noData) : `${sum.percent}%`}</b>
          <span>${esc(t.today)}</span></p>
        ${missing && sum.measured ? `<p class="note">${esc(t.unmeasured(missing))}</p>` : ""}`;
    }
    return `
      <li>
        <p class="name"><a href="${esc(r.url)}" rel="noopener">${esc(r[lang])}</a>
          <span class="state ${r.up ? "ok" : "down"}">${esc(r.up ? t.up : t.down)}</span></p>
        ${history}
      </li>`;
  });
  return `<ul class="services">${rows.join("")}</ul>${missingHistory(read, t)}`;
}

// ---------------------------------------------------------------- incidents
function minutes(incident) {
  const end = incident.end || incident.last_seen || incident.start;
  const ms = new Date(end) - new Date(incident.start);
  return Number.isFinite(ms) && ms >= 0 ? Math.max(1, Math.round(ms / 60000)) : null;
}

function duration(mins, t) {
  if (mins === null) return "—";
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  if (!h) return `${m} ${t.minutes}`;
  return m ? `${h} ${t.hours} ${m} ${t.minutes}` : `${h} ${t.hours}`;
}

// The incidents that touched a service on the page, newest day first. An older
// record joined everything that failed at the same time, also tools that are not
// on this page; its length is then the most it can have been for those named.
export function incidentDays(incidents, shown) {
  const names = new Set(shown.map((s) => s.url));
  const byDay = new Map();
  for (const incident of incidents || []) {
    if (!incident || !incident.start || incident.scope === "internal") continue;
    const urls = incident.services || [];
    const services = shown.filter((s) => urls.includes(s.url));
    if (!services.length) continue;
    const date = incident.start.slice(0, 10);
    if (!byDay.has(date)) byDay.set(date, []);
    byDay.get(date).push({
      start: incident.start,
      open: !incident.end,
      minutes: minutes(incident),
      // One failed round failed for all of them at once: nothing is uncertain.
      atMost:
        !incident.scope &&
        incident.samples !== 1 &&
        urls.some((u) => !names.has(u)),
      services,
    });
  }
  return [...byDay.entries()]
    .sort(([a], [b]) => (a < b ? 1 : -1))
    .map(([date, list]) => ({
      date,
      list: list.sort((a, b) => (a.start < b.start ? 1 : -1)),
    }));
}

export function renderIncidents(read, shown, t, lang) {
  if (read.status !== "ok") return "";
  const days = incidentDays(read.state.incidents, shown);
  const body = days.length
    ? days
        .map(({ date, list }, n) => {
          const total = list.reduce((a, i) => a + (i.minutes || 0), 0);
          const rows = list
            .map(
              (i) => `
            <li><b>${esc(i.start.slice(11, 16))}</b>
              <span class="state ${i.open ? "down" : "ok"}">${esc(i.open ? t.ongoing : t.resolved)}</span>
              <span>${i.atMost ? `${esc(t.atMost)} ` : ""}${esc(duration(i.minutes, t))}</span>
              <span class="detail">${esc(i.services.map((s) => s[lang]).join(", "))}</span></li>`,
            )
            .join("");
          return `
        <details${n === 0 ? " open" : ""}><summary><b>${esc(date)}</b>
          <span>${esc(t.incidentCount(list.length))} · ${esc(t.inTotal(duration(total, t)))}</span></summary>
          <ul class="incidents">${rows}</ul></details>`;
        })
        .join("")
    : `<p class="note">${esc(t.noIncidents)}</p>`;
  const oldest = (read.state.incidents || []).reduce(
    (a, i) => (i.start && (!a || i.start < a) ? i.start : a),
    "",
  );
  return `<h2>${esc(t.incidents)}</h2>${body}${
    oldest ? `<p class="note">${esc(t.incidentsSince(oldest.slice(0, 10)))}</p>` : ""
  }`;
}

export function renderMethod(read, t) {
  const strict = read.status === "ok" && read.state.strict_since;
  return `<p class="note method">${esc(t.method)}${
    strict ? ` ${esc(t.methodBefore(strict.slice(0, 10)))}` : ""
  }</p>
  <p class="legend"><i class="ok"></i>${esc(t.legendOk)} <i class="some"></i>${esc(t.legendSome)}
    <i class="bad"></i>${esc(t.legendBad)} <i class="nodata"></i>${esc(t.noData)}</p>`;
}

export const AVAILABILITY_CSS = `
  .services{list-style:none;margin:0;padding:0;border:1px solid var(--line);border-radius:8px}
  .services li{padding:1rem 1.1rem;border-bottom:1px solid var(--line)}
  .services li:last-child{border-bottom:0}
  .name{display:flex;justify-content:space-between;align-items:baseline;gap:1rem;margin:0;font-weight:600}
  .name a{color:var(--fg);text-decoration:none}
  .name a:hover{text-decoration:underline}
  .name .state{font-size:.9rem}
  .strip{display:flex;gap:2px;height:2rem;margin:.6rem 0 .35rem}
  .strip i{flex:1 1 0;min-width:1px;border-radius:1px}
  .strip i,.legend i{background:var(--ok)}
  i.some{background:var(--warn)!important}
  i.bad{background:var(--down)!important}
  i.nodata{background:var(--line)!important}
  .strip i.short{opacity:.55}
  .span{display:flex;align-items:baseline;gap:.7rem;margin:0;color:var(--muted);font-size:.8rem}
  .span b{flex:1;text-align:center;color:var(--fg);font-size:.95rem;font-variant-numeric:tabular-nums}
  .legend{margin:.6rem 0 0;color:var(--muted);font-size:.8rem}
  .legend i{display:inline-block;width:.7rem;height:.7rem;border-radius:2px;margin:0 .35rem 0 .8rem;vertical-align:-1px}
  .legend i:first-child{margin-left:0}
  details{border-bottom:1px solid var(--line);padding:.55rem 0}
  summary{cursor:pointer}
  summary span{color:var(--muted);font-size:.85rem;margin-left:.6rem}
  .incidents{list-style:none;margin:.5rem 0 .3rem;padding:0 0 0 1.1rem}
  .incidents li{display:grid;grid-template-columns:3.2rem 5.5rem 7.5rem 1fr;gap:.2rem .6rem;padding:.25rem 0;font-size:.88rem}
  .incidents .state{font-size:.88rem}
  @media (max-width:32rem){
    .strip{gap:1px;height:1.7rem}
    .services li{padding:.85rem .8rem}
    .incidents li{grid-template-columns:3.2rem 5.5rem 1fr}
    .incidents .detail{grid-column:1/-1}
  }
`;
