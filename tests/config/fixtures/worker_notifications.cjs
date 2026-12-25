// Behavioral host for the real service-worker source; no product code copied.
const fs = require("node:fs");
const vm = require("node:vm");
const origin = "https://owned.invalid";
const handlers = new Map();
const shown = [];
const cacheCalls = [];
let windows = [];
let opened = [];
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8"), {
  self: {
    location: { origin }, navigator: { onLine: true }, skipWaiting() {},
    addEventListener(name, handler) { handlers.set(name, handler); },
    registration: {
      async showNotification(title, options) { shown.push({ title, ...options }); },
    },
  },
  clients: {
    async matchAll() { return windows; },
    async openWindow(url) { opened.push(url); },
  },
  caches: { async open(name) { cacheCalls.push(name); }, async delete() {} },
  URL, Headers, Response,
});
async function dispatch(name, event) {
  const waits = [];
  handlers.get(name)({ ...event, waitUntil(value) { waits.push(value); } });
  await Promise.all(waits);
}
async function push(text) {
  shown.length = 0;
  const data = text === null ? null : { json: () => JSON.parse(text) };
  await dispatch("push", { data });
  return shown[0];
}
function page(path, { controlled = true, host = origin } = {}) {
  const log = [];
  return {
    url: host + path, log,
    async focus() { log.push("focus"); return this; },
    async navigate(url) {
      if (!controlled) throw new TypeError("not controlled");
      log.push(url);
      return this;
    },
  };
}
async function click(url, open) {
  windows = open;
  opened = [];
  let closed = false;
  await dispatch("notificationclick", {
    notification: { data: { url }, close() { closed = true; } },
  });
  return { opened, closed, windows: open.map((w) => w.log) };
}
(async () => {
  const review = "/security/keeper/review/";
  const note = (url) => JSON.stringify({ title: "SciTeX", body: "waits", url, tag: "keeper" });
  const target = {};
  for (const url of ["https://evil.invalid/", "//evil.invalid/", "/\\evil.invalid/",
    "javascript:alert(1)", 7]) {
    target[url] = (await push(note(url))).data.url;
  }
  console.log(JSON.stringify({
    shown: await push(note(review)),
    without_data: await push(null),
    with_broken_data: await push("{"),
    foreign_targets: Object.values(target),
    click_without_window: await click(origin + review, [page("/apps/")]),
    click_with_window: await click(origin + review, [page("/apps/"), page(review)]),
    click_with_uncontrolled_window: await click(
      origin + review, [page(review, { controlled: false })]),
    click_with_foreign_window: await click(
      origin + review, [page(review, { host: "https://evil.invalid" })]),
    cache_calls: cacheCalls,
  }));
})().catch((error) => { console.error(error); process.exitCode = 1; });
