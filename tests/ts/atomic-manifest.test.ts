// @vitest-environment node
/** A reader that loops on the manifest while builds write it sees only whole ones. */
import {
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Worker } from "node:worker_threads";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { build, type Plugin } from "vite";
import { atomicManifest } from "../../vite.atomic-manifest";

const ENTRIES = 150;
const BUILDS = 8;

// Runs in its own thread, so it also reads while the build is writing.
const READER = `
const { readFileSync } = require("node:fs");
const { parentPort, workerData } = require("node:worker_threads");
const stop = new Int32Array(workerData.stop);
const seen = { reads: 0, broken: 0, versions: [] };
while (Atomics.load(stop, 0) === 0) {
  try {
    const version = JSON.parse(readFileSync(workerData.path, "utf8"))["e0.js"].file;
    if (!seen.versions.includes(version)) seen.versions.push(version);
  } catch {
    seen.broken += 1;
  }
  seen.reads += 1;
  if (seen.reads === 1) parentPort.postMessage("reading");
}
parentPort.postMessage(seen);
`;

type Seen = { reads: number; broken: number; versions: string[] };

let root = "";
let manifestFile = "";

async function buildVersion(version: number, plugins: Plugin[]) {
  const input = Array.from({ length: ENTRIES }, (_, i) => join(root, `e${i}.js`));
  input.forEach((file, i) => writeFileSync(file, `window.e${i} = "${version}";\n`));
  await build({
    root,
    configFile: false,
    logLevel: "silent",
    plugins,
    build: {
      outDir: "out",
      emptyOutDir: false,
      manifest: true,
      minify: false,
      rollupOptions: { input },
    },
  });
}

async function readWhileBuilding(plugins: () => Plugin[]): Promise<Seen> {
  await buildVersion(0, plugins());
  const stop = new SharedArrayBuffer(4);
  const reader = new Worker(READER, {
    eval: true,
    workerData: { path: manifestFile, stop },
  });
  await new Promise((done) => reader.once("message", done));
  const seen = new Promise<Seen>((done) => reader.once("message", done));
  for (let version = 1; version <= BUILDS; version += 1) {
    await buildVersion(version, plugins());
  }
  Atomics.store(new Int32Array(stop), 0, 1);
  return seen;
}

describe("atomicManifest", () => {
  beforeEach(() => {
    root = mkdtempSync(join(tmpdir(), "atomic-manifest-"));
    mkdirSync(join(root, "out"));
    manifestFile = join(root, "out/.vite/manifest.json");
  });
  afterEach(() => rmSync(root, { recursive: true, force: true }));

  it("shows a looping reader only the old or the new manifest", async () => {
    const seen = await readWhileBuilding(() => [atomicManifest()]);
    expect({ broken: seen.broken, sawChange: seen.versions.length > 1 }).toEqual({
      broken: 0,
      sawChange: true,
    });
  }, 60_000);

  // Shows that the reader above can catch the fault at all.
  it("lets the same reader see a broken manifest without the plugin", async () => {
    const seen = await readWhileBuilding(() => []);
    expect(seen.broken).toBeGreaterThan(0);
  }, 60_000);

  it("writes what Vite made and leaves nothing else beside it", async () => {
    await buildVersion(0, []);
    const byVite = readFileSync(manifestFile, "utf8");
    rmSync(manifestFile);
    await buildVersion(0, [atomicManifest()]);
    expect([
      readdirSync(join(root, "out/.vite")),
      readFileSync(manifestFile, "utf8"),
    ]).toEqual([["manifest.json"], byVite]);
  }, 60_000);
});
