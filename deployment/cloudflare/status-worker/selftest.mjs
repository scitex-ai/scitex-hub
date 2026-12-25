// Self-check for the internals renderer. Run by deploy.sh BEFORE uploading, so a
// renderer that throws or silently drops a section cannot reach production.
//
//   node selftest.mjs      exit 0 = pass, exit 1 = fail (names what broke)
//
// WHY THIS EXISTS: the page's whole job is to be trustworthy during an incident.
// A section that renders blank because a key was renamed upstream looks exactly
// like "nothing to report" — the one failure mode a status page must not have.
// These assertions are the mechanical barrier against that.
//
// The fixture below mirrors the REAL shapes written by
// apps/infra/public_app/views/status/*.py. When a check there grows or renames a
// field, update the fixture in the same commit — that is the point of it.

import { renderInternals } from "./internals.js";

const T = {
  internals: "Internal metrics",
  internalsMissing: "MISSING-MARKER",
  internalsSchema: "SCHEMA-MARKER",
  internalsEmpty: "EMPTY-MARKER",
  partial: "PARTIAL-MARKER",
  measuredAt: "Internals measured at",
  unavailable: "unavailable",
  system: "System resources",
  cpu: "CPU", memory: "Memory", disk: "Disk", gpu: "GPU",
  diskIo: "Disk I/O (total)", netIo: "Network I/O (total)",
  users: "Users", registered: "registered", cores: "cores", logical: "logical",
  available: "available", used: "used", none: "None available",
  containers: "Containers", apis: "Internal APIs", ssh: "SSH services",
  stores: "Data stores", compute: "Compute", orgs: "Git organisations",
  packages: "Package versions", visitors: "Visitor pool",
  colService: "Service", colState: "State", colDetail: "Detail",
  colOrg: "Organisation", colPackage: "Package", colVersion: "Version",
  colSlot: "Slot", slot: "Slot", allocated: "In use", free: "Free",
  expiresIn: "expires in", minutes: "min", slotsAllocated: "slots in use",
  djangoRecordMissing: "Django record missing",
};

const FIXTURE = {
  schema: "scitex-hub.status/1",
  generated_at: "2026-08-04T01:00:00+00:00",
  deadline_seconds: 8.0,
  complete: false,
  status_data: {
    unknown_checks: [
      { name: "Gitea Organisations", check: "check_gitea_orgs", message: "timed out after 8s" },
    ],
    system: {
      cpu_percent: 67.5, cpu_cores: 10, cpu_cores_logical: 12,
      cpu_name: "12th Gen Intel(R) Core(TM) i5-1235U",
      memory_percent: 27.7, memory_available_gb: 45.2, memory_total_gb: 62.5,
      gpu_info: "Intel Integrated Graphics",
      disk_read_mb: 401794.21, disk_write_mb: 7518985.74,
      net_sent_mb: 344.66, net_recv_mb: 243.76,
    },
    disk: { total_tb: 10.78, used_tb: 8.62, free_tb: 2.16, percent_used: 79.9, is_healthy: true },
    registered_users: { total: 72 },
    services: [
      { name: "django", status: "running", display_status: "running (healthy)",
        health_status: "healthy", health_class: "healthy", is_running: true,
        is_healthy: true, image: "scitex-hub:0.19.0" },
      { name: "celery-worker", status: "exited", display_status: "exited",
        health_status: null, health_class: "down", is_running: false,
        is_healthy: false, image: "scitex-hub:0.19.0" },
    ],
    ssh_services: [
      { name: "Workspace SSH Gateway", status: "healthy", health_class: "healthy",
        public_url: "ssh.scitex.ai", banner: "SSH-2.0-OpenSSH_9.2", error: null },
    ],
    api_services: [
      { name: "Gitea API", status: "healthy", health_class: "healthy",
        public_url: "https://git.scitex.ai", details: "v1.22", response_time_ms: 71 },
    ],
    gitea_orgs: [
      { name: "scitex-ai", status: "gitea-only", health_class: "warning",
        details: "SciTeX (Django record missing)", django_record: false },
    ],
    package_versions: [
      { name: "SciTeX", package: "scitex", version: "2.29.3", icon: "fa-flask", is_installed: true },
      { name: "Missing One", package: "nope", version: "Not installed", is_installed: false },
    ],
    database: { is_running: true, status: "connected", health_class: "healthy",
                backend: "postgresql", name: "scitex_hub" },
    redis: { is_running: true, status: "connected", health_class: "healthy" },
    slurm: { is_running: true, status: "running", health_class: "healthy",
             message: "✓ SLURM services running", partitions: "debug up", jobs: "No jobs running" },
    apptainer: { is_running: true, status: "available", health_class: "healthy",
                 version: "1.3.3", can_execute: true, message: "✓ Container runtime functional" },
    visitor_pool: {
      pool_status: { allocated: 1, total: 16 },
      allocations: [
        { slot_number: 1, status: "allocated", expires_at: "2026-08-04T02:00:00Z",
          minutes_remaining: 55, visitor_username: "visitor-001", is_current_user: false },
        { slot_number: 2, status: "free", expires_at: null, minutes_remaining: null,
          visitor_username: null, is_current_user: false },
      ],
    },
  },
};

let failures = 0;
function check(label, condition) {
  if (!condition) {
    console.error(`FAIL  ${label}`);
    failures += 1;
  } else {
    console.log(`ok    ${label}`);
  }
}

const html = renderInternals(FIXTURE, T);

// Every section /server-status/ shows must appear. This is the "減らさないで
// ください" guarantee, mechanically enforced rather than remembered.
for (const heading of [
  T.system, T.containers, T.apis, T.ssh, T.stores, T.compute, T.orgs,
  T.packages, T.visitors,
]) {
  check(`section rendered: ${heading}`, html.includes(heading));
}

// Values, not just headings — a section can render with every row empty.
check("cpu percent shown", html.includes("67.5%"));
check("cpu model shown", html.includes("12th Gen Intel"));
check("memory capacity shown", html.includes("45.2 GB / 62.5 GB"));
check("disk capacity shown", html.includes("8.62 TB / 10.78 TB"));
check("registered users shown", html.includes("72"));
check("container name shown", html.includes("django"));
check("container image shown", html.includes("scitex-hub:0.19.0"));
check("failed container state shown", html.includes("exited"));
check("ssh endpoint shown", html.includes("ssh.scitex.ai"));
check("api response time shown", html.includes("71 ms"));
check("gitea org shown", html.includes("scitex-ai"));
check("package version shown", html.includes("2.29.3"));
check("postgres backend shown", html.includes("postgresql"));
check("slurm message shown", html.includes("SLURM services running"));
check("apptainer version shown", html.includes("1.3.3"));
check("visitor slot occupant shown", html.includes("visitor-001"));
check("visitor slot expiry shown", html.includes("55"));
check("free slot shown", html.includes(T.free));
check("pool summary shown", html.includes("1 / 16"));

// Partial results must be announced, not smoothed over.
check("partial banner shown", html.includes(T.partial));
check("timed-out check named", html.includes("Gitea Organisations"));

// An unrecognised health word must never paint a row green.
check("down container is not styled ok", !html.includes('class="state ok">exited'));

// Degradation paths.
const missing = renderInternals(null, T);
check("null upstream reports its absence", missing.includes(T.internalsMissing));
check("null upstream still labels the section", missing.includes(T.internals));

const wrongSchema = renderInternals({ schema: "something-else/9", status_data: {} }, T);
check("unknown schema refuses to render", wrongSchema.includes(T.internalsSchema));
check("unknown schema names the schema it saw", wrongSchema.includes("something-else/9"));

const emptyPayload = renderInternals({ schema: "scitex-hub.status/1", status_data: {} }, T);
check("empty payload says so", emptyPayload.includes(T.internalsEmpty));

// NEGATIVE CONTROL for every "section rendered" check above. Those pass for free
// if the assertion cannot tell presence from absence — so prove it can: with no
// data, not one of those headings may appear. Without this block, a renderer that
// emitted every heading unconditionally would score a perfect pass while showing
// nothing.
for (const heading of [
  T.system, T.containers, T.apis, T.ssh, T.stores, T.compute, T.orgs,
  T.packages, T.visitors,
]) {
  check(`section absent when no data: ${heading}`, !emptyPayload.includes(heading));
}

// Same discrimination test for the partial-results banner: it must appear only
// when a check actually timed out.
const allComplete = renderInternals(
  {
    schema: "scitex-hub.status/1",
    status_data: { unknown_checks: [], database: { status: "connected", health_class: "healthy" } },
  },
  T,
);
check("partial banner absent when nothing timed out", !allComplete.includes(T.partial));
check("complete payload still renders its section", allComplete.includes(T.stores));

// Escaping: a container name is attacker-influencable in principle, and this
// page is public.
const injected = renderInternals(
  {
    schema: "scitex-hub.status/1",
    status_data: { services: [{ name: "<script>x</script>", status: "running", health_class: "healthy" }] },
  },
  T,
);
check("html in a value is escaped", !injected.includes("<script>x</script>"));
check("escaped form is present", injected.includes("&lt;script&gt;"));

// The entry module must parse and still export a fetch handler. A syntax error
// or a broken import here uploads fine and then 500s on every request, which on
// THIS page is indistinguishable from the outage it is meant to report.
try {
  const mod = await import("./worker.js");
  check("worker.js parses and exports fetch", typeof mod.default?.fetch === "function");

  // The hub answers PARTIAL results at its own 8 s deadline. If we hang up
  // first, we discard exactly the responses this page exists to show, and
  // report "the hub did not answer" during every slow-check event — a lie that
  // reads as an outage. Assert the ordering rather than trusting two constants
  // to stay in sync by memory.
  check(
    `upstream timeout (${mod.UPSTREAM_TIMEOUT_MS}ms) outlives hub deadline (${mod.HUB_DEADLINE_MS}ms)`,
    mod.UPSTREAM_TIMEOUT_MS > mod.HUB_DEADLINE_MS,
  );
} catch (err) {
  check(`worker.js imports cleanly (${err && err.message})`, false);
}

// ---------------------------------------------------------------------------
// Timeline (history.js)
//
// The timeline's failure mode is worse than a blank section: a bar strip that
// shows green for days it never measured asserts uptime nobody observed. Most of
// these checks exist to prove the renderer can tell "measured and fine" from
// "not measured", in both directions.
// ---------------------------------------------------------------------------

const { recordSample } = await import("./history.js");

const UP = [
  { url: "https://scitex.ai/", up: true },
  { url: "https://git.scitex.ai/", up: true },
];
const DOWN = [
  { url: "https://scitex.ai/", up: false },
  { url: "https://git.scitex.ai/", up: true },
];

// Drive a whole synthetic outage: fine, fine, down, down, recovered.
let st = { days: {}, incidents: [], last: null };
st = recordSample(st, UP, "2026-08-04T00:00:00.000Z");
st = recordSample(st, UP, "2026-08-04T00:05:00.000Z");
check("no incident opened while everything is up", st.incidents.length === 0);

st = recordSample(st, DOWN, "2026-08-04T00:10:00.000Z");
check("an incident opens on the first down sample", st.incidents.length === 1);
check("open incident has no end", st.incidents[0].end === null);

st = recordSample(st, DOWN, "2026-08-04T00:15:00.000Z");
check(
  "a second consecutive down sample does NOT open a second incident",
  st.incidents.length === 1,
);

st = recordSample(st, UP, "2026-08-04T00:20:00.000Z");
check("incident closes on recovery", st.incidents[0].end === "2026-08-04T00:20:00.000Z");
// Exact set, not membership. `services.includes(<a url literal>)` is what
// CodeQL flags as js/incomplete-url-substring-sanitization (high severity): the
// rule cannot tell Array.includes (exact equality) from String.includes
// (substring), and a substring URL test is a real vulnerability pattern. It was
// a false positive HERE — this is a test assertion over a fixture, not a
// security control — but the fix is strictly better than a suppression: it
// asserts WHICH services the incident names, so a second service leaking into
// the list now fails instead of passing.
check(
  "incident names exactly the affected service",
  JSON.stringify(st.incidents[0].services) === JSON.stringify(["https://scitex.ai/"]),
);
check("recovery does not open a new incident", st.incidents.length === 1);

const day = st.days["2026-08-04"];
check("day counted every sample", day.n === 5);
check("day counted only the down ones as down", day.down["https://scitex.ai/"] === 2);
check("a service that stayed up has no down count", day.down["https://git.scitex.ai/"] === undefined);

// Retention: a day older than the window must fall out.
let old = { days: { "2026-01-01": { n: 288, down: {} } }, incidents: [], last: null };
old = recordSample(old, UP, "2026-08-04T00:00:00.000Z");
check("days beyond the retention window are pruned", old.days["2026-01-01"] === undefined);
check("the current day survives pruning", old.days["2026-08-04"] !== undefined);

// THE HONESTY CHECKS of the page, and the reason most of this file exists.
const {
  availability, incidentDays, percent, renderIncidents, renderMethod, renderServices, serviceDays,
} = await import("./availability.js");
const { SERVICES, SHOWN, isExpected } = await import("./services.js");
const { T: WORDS } = await import("./strings.js");
const EN = WORDS.en;
const HOME = "https://scitex.ai/";
const STAGING = "https://stag.scitex.ai/";
const read = (state) => ({ status: "ok", state });

// --- a day nobody measured is grey, never uptime
const three = serviceDays(st.days, HOME, "2026-08-05", 3);
check("a strip spans the days asked for", three.length === 3);
check("days without a check are nodata", three.filter((d) => d.state === "nodata").length === 2);
check("a day with failed checks is not ok", three.find((d) => d.date === "2026-08-04").state === "bad");
let clean = { days: {}, incidents: [], last: null };
for (let i = 0; i < 3; i++) clean = recordSample(clean, UP, `2026-08-04T0${i}:00:00.000Z`);
check("a clean day is ok", serviceDays(clean.days, HOME, "2026-08-04", 1)[0].state === "ok");
check("a day with few checks says so", serviceDays(clean.days, HOME, "2026-08-04", 1)[0].short);
check("a service without any check has no percentage", availability(serviceDays({}, HOME, "2026-08-04")).percent === null);

// --- one service each: a dead one does not pull down the others
const month = {};
for (let i = 1; i <= 30; i++) {
  month[`2026-11-${String(i).padStart(2, "0")}`] = { n: 288, down: { [STAGING]: 288, ...(i === 7 ? { [HOME]: 3 } : {}) } };
}
const home = availability(serviceDays(month, HOME, "2026-11-30", 30));
check("the website counts its own failures only", home.failed === 3 && home.taken === 30 * 288);
check(`and its percentage is over all checks (${home.percent})`, home.percent === "99.96");
check("a service that was down all the time reads 0.00", availability(serviceDays(month, STAGING, "2026-11-30", 30)).percent === "0.00");
check("three failed checks make a day amber", serviceDays(month, HOME, "2026-11-30", 30)[6].state === "some");

// --- no number prettier than the data
check("one failure in 100000 is not 100", percent(99999, 100000) === "99.99");
check("99.996 is not rounded up", percent(249990, 250000) === "99.99");
check("100 means no failure", percent(288, 288) === "100.00");
check("a clean fraction keeps its value", percent(9994, 10000) === "99.94");

// --- a service that was added later counts from its first day
{
  const NEWCOMER = "https://scitex.ai/new/";
  const old = { v: 1, days: { ...month }, incidents: [], last: {} };
  const later = recordSample(old, [...UP, { url: NEWCOMER, up: true, shown: true }], "2026-12-01T00:00:00.000Z");
  const days = serviceDays(later.days, NEWCOMER, "2026-12-01", 31);
  check("the days before it are nodata", days.slice(0, 30).every((d) => d.state === "nodata"));
  check("and it counts from its first check", days[30].taken === 1 && days[30].state === "ok");
  check("the old services keep their old days", serviceDays(later.days, HOME, "2026-12-01", 31)[0].taken === 288);
  check("no old day is rewritten", JSON.stringify(later.days["2026-11-07"]) === JSON.stringify(month["2026-11-07"]));
  const same = recordSample({ ...old, days: { "2026-12-01": { n: 60, down: { [HOME]: 2 } } } }, UP, "2026-12-01T05:00:00.000Z");
  const day = serviceDays(same.days, HOME, "2026-12-01", 1)[0];
  check("a day begun by the old recorder goes on", day.taken === 61 && day.failed === 2);
}

// --- which answer counts
const page = SERVICES.find((s) => s.url === HOME);
const apps = SERVICES.find((s) => s.url === "https://scitex.ai/apps/store/");
for (const [name, service, status, at, want] of [
  ["the page itself", page, 200, HOME, true],
  ["the page behind a redirect of the same site", page, 200, "https://scitex.ai/landing/", true],
  ["the sign-in of the same site", apps, 200, "https://scitex.ai/auth/login/?next=/apps/store/", true],
  ["not found", apps, 404, apps.url, false],
  ["forbidden", page, 403, HOME, false],
  ["a server error", page, 502, HOME, false],
  ["no answer", page, 0, "", false],
  ["another site's page", page, 200, "https://example.org/", false],
]) {
  check(`${name} is ${want ? "" : "not "}the expected answer`, isExpected(service, status, at) === want);
}

// --- what an outsider sees
check("the page lists what people use, the website first", SHOWN[0].url === HOME && SHOWN.length >= 4);
for (const url of [STAGING, "https://umami.scitex.ai/", "https://openalex.scitex.ai/health"]) {
  check(`${url} is checked but not on the page`, SERVICES.some((s) => s.url === url && !s.shown));
}
check("the staff-only board is not checked as a service", !SERVICES.some((s) => s.url.includes("/apps/cards/")));
check("the services are named in both languages", SERVICES.every((s) => s.en && s.ja));

// --- the texts exist in both languages, and none is left over from the old page
check(
  "both languages have the same texts",
  Object.keys(WORDS.en).sort().join() === Object.keys(WORDS.ja).sort().join(),
);

// --- incidents: all that are kept, folded by day
{
  const incidents = [];
  for (let i = 0; i < 60; i++) {
    const start = new Date(Date.parse("2026-12-10T00:00:00Z") + i * 6 * 3600000);
    incidents.unshift({ start: start.toISOString(), end: new Date(+start + 300000).toISOString(), services: [HOME], samples: 1 });
  }
  incidents.push({ start: "2026-12-09T00:00:00.000Z", end: "2026-12-09T09:00:00.000Z", services: [HOME, STAGING], samples: 9 });
  incidents.push({ start: "2026-12-08T00:00:00.000Z", end: "2026-12-08T09:00:00.000Z", services: [STAGING], samples: 9 });
  const days = incidentDays(incidents, SHOWN);
  check("every incident of a service on the page is there", days.reduce((a, d) => a + d.list.length, 0) === 61);
  check("newest day first", days[0].date === "2026-12-24" && days.at(-1).date === "2026-12-09");
  check("an incident of an inner tool alone is not", !days.some((d) => d.date === "2026-12-08"));
  const mixed = days.at(-1).list[0];
  check("one mixed with an inner tool says 'at most' and names only the service", mixed.atMost && mixed.services.length === 1);
  const once = incidentDays([{ start: "2026-12-09T00:00:00.000Z", end: "2026-12-09T00:05:00.000Z", services: [STAGING, "https://git.scitex.ai/", HOME], samples: 1 }], SHOWN)[0].list[0];
  check("one failed round needs no 'at most'", !once.atMost);
  check("services are named in the order of the page", once.services.map((s) => s.url).join() === `${HOME},https://git.scitex.ai/`);
  const html = renderIncidents(read({ days: {}, incidents }), SHOWN, EN, "en");
  check("each day folds", (html.match(/<details/g) || []).length === days.length);
  check("the newest day is open", (html.match(/<details open/g) || []).length === 1);
  check("the page says from when on incidents are recorded", html.includes("2026-12-08"));
  check("no inner tool is named", !html.includes("Staging") && !html.includes("stag."));
  const none = renderIncidents(read(clean), SHOWN, EN, "en");
  check("no incident says so", none.includes(EN.noIncidents) && !none.includes("<details"));
}

// --- an inner tool's outage does not lengthen one of the site
{
  const inner = (up) => ({ url: STAGING, up, shown: false });
  const site = (up) => ({ url: HOME, up, shown: true });
  let two = { days: {}, incidents: [], last: null };
  two = recordSample(two, [site(true), inner(false)], "2026-12-26T00:00:00.000Z");
  two = recordSample(two, [site(false), inner(false)], "2026-12-26T00:05:00.000Z");
  two = recordSample(two, [site(true), inner(false)], "2026-12-26T00:10:00.000Z");
  const site1 = two.incidents.filter((i) => i.scope === "page");
  check("the site's outage ends when the site is back", site1.length === 1 && site1[0].end === "2026-12-26T00:10:00.000Z");
  check("the inner one goes on by itself", two.incidents.find((i) => i.scope === "internal").end === null);
  check("and names only the inner tool", two.incidents.find((i) => i.scope === "internal").services.join() === STAGING);
  const begun = { days: {}, incidents: [{ start: "2026-12-26T00:00:00.000Z", end: null, services: [HOME], samples: 1 }], last: null };
  const closed = recordSample(begun, [site(true), inner(true)], "2026-12-26T00:05:00.000Z");
  check("an incident begun by the old recorder is closed", closed.incidents.length === 1 && closed.incidents[0].end !== null);
}

// --- a store that cannot be read says so; the state now still stands
const NOW = SHOWN.map((s) => ({ ...s, up: true }));
for (const [status, text] of [
  ["unbound", EN.timelineUnbound], ["error", EN.timelineError], ["schema", EN.timelineSchema], ["empty", EN.timelineEmpty],
]) {
  const html = renderServices(NOW, { status, state: {}, detail: "" }, EN, "en", "2026-12-25");
  check(`a store that is ${status} says so`, html.includes(text) && !html.includes("%") && html.includes(EN.up));
}

// --- the page as a whole, through the Worker, with the answers of a stand-in
{
  const { default: worker } = await import("./worker.js");
  const real = globalThis.fetch;
  const asked = [];
  let answer = 200;
  globalThis.fetch = async (url) => {
    asked.push(String(url));
    if (String(url).endsWith("/api/status/")) return Response.json(FIXTURE);
    return { status: String(url).includes("git.") ? answer : 200, url: String(url) };
  };
  const FULLSTATE = { ...ninetyDaysOf(month), strict_since: "2026-12-25T06:00:00.000Z" };
  const env = { HISTORY: { get: async (key) => (key === "history" ? FULLSTATE : null) } };
  const get = async (path) => (await worker.fetch(new Request(`https://status.scitex.ai${path}`), env)).text();
  try {
    const main = await get("/");
    check("the page says all is well when what people use is up", main.includes(EN.allUp));
    check("one strip and one percentage for each service", (main.match(/class="strip"/g) || []).length === SHOWN.length && (main.match(/<b>[\d.]+%<\/b>/g) || []).length === SHOWN.length);
    check("the method stands on the page", main.includes("Every 5 minutes") && main.includes("rounded down"));
    check("and since when only the expected page counts", main.includes("Before 2026-12-25"));
    for (const word of ["django", "postgresql", "SLURM", "scitex-hub:0.19.0", "visitor-001", "Staging", "/internal"]) {
      check(`an outsider does not read: ${word}`, !main.includes(word));
    }
    check("and the hub is not asked for its inner readings", !asked.some((u) => u.endsWith("/api/status/")));
    const inner = await get("/internal");
    for (const word of ["django", "postgresql", "Staging", "HTTP 200"]) check(`the inner page has: ${word}`, inner.includes(word));
    const ja = await get("/?lang=ja");
    check("the Japanese page is Japanese", ja.includes("ウェブサイト") && ja.includes("過去の障害") && !ja.includes("Operational"));
    answer = 404;
    const down = await get("/");
    check("a page that is not found counts as down", down.includes(EN.someDown(1)) && down.includes(EN.down));
    const api = JSON.parse(await get("/api/status"));
    check("the API agrees with the page", api.ok === false && api.availability.length === SHOWN.length);
    check("the API lists the services of the page and no other", api.services.map((s) => s.url).join() === SHOWN.map((s) => s.url).join());
    check("a slow check of the hub is named in words", JSON.stringify(api.upstream).includes("Gitea Organisations") && !JSON.stringify(api.upstream).includes("check_gitea_orgs"));
    globalThis.fetch = async (url) => {
      if (String(url).endsWith("/api/status/")) return Response.json(FIXTURE);
      throw Object.assign(new Error("connect to 10.1.2.3 refused"), { name: String(url).includes("git.") ? "TimeoutError" : "TypeError" });
    };
    const broken = JSON.parse(await get("/api/status"));
    check("a failed check is said in a fixed word", broken.services.every((s) => ["timeout", "no answer"].includes(s.error)) && new Set(broken.services.map((s) => s.error)).size === 2);
    check("and the platform's message stays inside", !JSON.stringify(broken).includes("10.1.2.3") && !(await get("/")).includes("10.1.2.3") && !(await get("/internal")).includes("10.1.2.3"));
  } finally {
    globalThis.fetch = real;
  }
}

function ninetyDaysOf(days) {
  return { v: 1, days, incidents: [], last: {}, updated: "2026-12-25T06:00:00.000Z" };
}

check("the method stands without a start of the stricter count", !renderMethod(read({ days: {} }), EN).includes("Before "));

// Escaping, same reason as the internals section: this page is public.
const evil = [{ url: "https://x/<script>y</script>", en: "<script>y</script>", ja: "", up: false }];
check("html in a service is escaped", !renderServices(evil, read(clean), EN, "en", "2026-08-04").includes("<script>y"));

try {
  const mod = await import("./worker.js");
  check("worker.js exports the cron recorder", typeof mod.default?.scheduled === "function");
} catch (err) {
  check(`worker.js imports cleanly for the timeline check (${err && err.message})`, false);
}

// ---------------------------------------------------------------------------
// The record is safe. A write replaces everything, so the recorder must refuse
// whenever what it read is not the record. The store here is a real one in
// memory, with the two calls the Worker uses.
// ---------------------------------------------------------------------------

const { record, publicHistory, readHistory: read1, HISTORY_KEY, PREVIOUS_KEY } =
  await import("./history.js");

function store(entries = {}, broken = {}) {
  const data = new Map(Object.entries(entries).map(([k, v]) => [k, JSON.stringify(v)]));
  const writes = [];
  return {
    data,
    writes,
    json: (key) => JSON.parse(data.get(key) ?? "null"),
    HISTORY: {
      get: async (key) => {
        if (broken.get === key) throw new Error("read failed");
        const value = data.get(key);
        return value === undefined ? null : JSON.parse(value);
      },
      put: async (key, value) => {
        if (broken.put === key) throw new Error("write failed");
        writes.push(key);
        data.set(key, value);
      },
    },
  };
}

function ninetyDays(last = "2026-12-24") {
  const days = {};
  const cursor = new Date(`${last}T00:00:00Z`);
  for (let i = 0; i < 90; i++) {
    days[cursor.toISOString().slice(0, 10)] = { n: 288, down: { "https://git.scitex.ai/": i % 3 } };
    cursor.setUTCDate(cursor.getUTCDate() - 1);
  }
  return { v: 1, days, incidents: [], last: {}, updated: `${last}T23:55:00.000Z`, extra: "kept" };
}

const probeUp = async () => UP;
const NOON = "2026-12-25T12:00:00.000Z";
const FULL = ninetyDays();
const count = (state) => Object.keys(state.days).length;

for (const [name, entries, broken] of [
  ["the read fails", { [HISTORY_KEY]: FULL }, { get: HISTORY_KEY }],
  ["the format is unknown", { [HISTORY_KEY]: { ...FULL, v: 9 } }, {}],
  ["the record is gone but its copy is there", { [PREVIOUS_KEY]: FULL }, {}],
  ["the copy cannot be read", { [HISTORY_KEY]: FULL, [PREVIOUS_KEY]: FULL }, { get: PREVIOUS_KEY }],
  [
    "the record lacks days its copy has",
    { [HISTORY_KEY]: { ...FULL, days: { "2026-12-24": FULL.days["2026-12-24"] } }, [PREVIOUS_KEY]: FULL },
    {},
  ],
]) {
  const env = store(entries, broken);
  const before = JSON.stringify([...env.data]);
  const done = await record(env, probeUp, NOON);
  check(`nothing is written when ${name}`, !done.written && env.writes.length === 0 && JSON.stringify([...env.data]) === before);
  check(`and the reason is said when ${name}`, typeof done.reason === "string" && done.reason.length > 10);
}

// NEGATIVE CONTROL: a recorder that never writes would pass all of the above.
{
  const env = store({ [HISTORY_KEY]: FULL });
  const done = await record(env, probeUp, NOON);
  const now = env.json(HISTORY_KEY);
  check("a good record gets the round", done.written && now.days["2026-12-25"].n === 1);
  check("and keeps every day of the window", count(now) === 90 && now.days["2026-09-27"].n === 288);
  check("the first round of a day keeps the whole record as it was", JSON.stringify(env.json(PREVIOUS_KEY)) === JSON.stringify(FULL));
  check("the copy is written before the record", env.writes.join() === `${PREVIOUS_KEY},${HISTORY_KEY}`);
  env.writes.length = 0;
  await record(env, probeUp, "2026-12-25T12:05:00.000Z");
  check("the next round of the day writes only the record", env.writes.join() === HISTORY_KEY);
}

// A whole day must stay inside the 1000 writes a day of the free plan.
{
  const env = store({ [HISTORY_KEY]: FULL, [PREVIOUS_KEY]: ninetyDays("2026-12-23") });
  const start = Date.parse("2026-12-25T00:00:00.000Z");
  for (let i = 0; i < 288; i++) await record(env, probeUp, new Date(start + i * 300000).toISOString());
  check(`a whole day takes ${env.writes.length} writes`, env.writes.length === 289);
  check("a new day does not count as a lost one", env.json(HISTORY_KEY).days["2026-12-25"].n === 288);
}

{
  const env = store({ [HISTORY_KEY]: FULL }, { put: PREVIOUS_KEY });
  let failed = false;
  try {
    await record(env, probeUp, NOON);
  } catch {
    failed = true;
  }
  check("when the copy cannot be written, the record is not touched", failed && JSON.stringify(env.json(HISTORY_KEY)) === JSON.stringify(FULL));
}

{
  const env = store();
  const done = await record(env, probeUp, NOON);
  check("the very first round begins a record", done.written && env.json(HISTORY_KEY).days["2026-12-25"].n === 1);
}

// Incidents stay for as long as the days do.
{
  let many = { days: {}, incidents: [], last: null };
  const start = Date.parse("2026-10-01T00:00:00.000Z");
  for (let i = 0; i < 80; i++) {
    many = recordSample(many, DOWN, new Date(start + i * 86400000).toISOString());
    many = recordSample(many, UP, new Date(start + i * 86400000 + 300000).toISOString());
  }
  check("80 incidents in 80 days are all kept", many.incidents.length === 80);
  many = recordSample(many, UP, "2027-01-15T00:00:00.000Z");
  check(
    "incidents older than 90 days leave",
    many.incidents.length > 0 && many.incidents.length < 80 && many.incidents.every((i) => i.end >= "2026-10-17"),
  );
}

// The record for everybody.
{
  const env = store({ [HISTORY_KEY]: FULL });
  const open = publicHistory(await read1(env), "2026-12-25 12:00:00");
  check("the public record has every day", Object.keys(open.days).length === 90);
  const inside = publicHistory(
    {
      status: "ok",
      state: {
        days: { "2026-12-24": { n: 288, down: { "https://stag.scitex.ai/": 288, "https://scitex.ai/": 2 } } },
        incidents: [
          { start: "2026-12-24T00:00:00.000Z", end: "2026-12-24T01:00:00.000Z", services: ["https://stag.scitex.ai/", "https://scitex.ai/"], samples: 12, worst: 2, total: 10 },
          { start: "2026-12-23T00:00:00.000Z", end: "2026-12-23T01:00:00.000Z", services: ["https://umami.scitex.ai/"], samples: 12 },
          { start: "2026-12-22T00:00:00.000Z", end: null, services: ["https://stag.scitex.ai/"], samples: 1, scope: "internal" },
        ],
      },
    },
    "2026-12-25 12:00:00",
  );
  const written = JSON.stringify(inside);
  check("it names no address that is not on the page", !/stag\.|umami|openalex|apps\/cards/.test(written));
  check("and still counts those that are", inside.days["2026-12-24"].failed["https://scitex.ai/"] === 2 && inside.days["2026-12-24"].checked["https://scitex.ai/"] === 288);
  check("a joined incident keeps its service and says at most", inside.incidents.length === 1 && inside.incidents[0].at_most && inside.incidents[0].services.length === 1);
  check(
    "with the checks and the failures per address",
    open.days["2026-12-23"].checks === 288 && open.days["2026-12-23"].failed["https://git.scitex.ai/"] === 1,
  );
  check("and nothing but the named fields", Object.keys(open).join() === "schema,checked_at,history_status,updated,minutes_between_checks,days,incidents");
  const none = publicHistory(await read1(store({}, { get: HISTORY_KEY })), "2026-12-25 12:00:00");
  check("an unreadable record is no empty one", none.history_status === "error" && none.days === null && none.incidents === null);
  const worker = (await import("./worker.js")).default;
  const answer = await worker.fetch(new Request("https://status.scitex.ai/api/history.json"), env);
  const body = await answer.json();
  check("the address answers the record", answer.status === 200 && Object.keys(body.days).length === 90);
  check("and may be kept for 60 seconds", answer.headers.get("cache-control") === "public, max-age=60");
  check("a reader changes nothing", env.writes.length === 0);
}

console.log(failures === 0 ? "\nPASS" : `\nFAIL — ${failures} check(s)`);
process.exit(failures === 0 ? 0 : 1);
