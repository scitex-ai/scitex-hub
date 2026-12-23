/** The page of a project being set up loads once, when the setup has ended. */

import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";

import { afterEach, beforeEach, expect, it } from "vitest";

import { waitUntilReady } from "../../../apps/infra/project_app/static/project_app/ts/projects/preparing-wait";

const realFetch = globalThis.fetch;
let server: Server;
let asked: number;

/** A server that is still preparing for its first two answers. */
beforeEach(async () => {
  asked = 0;
  server = createServer((_request, response) => {
    asked += 1;
    if (asked <= 2) response.setHeader("Retry-After", "3");
    response.setHeader("Access-Control-Allow-Origin", "*");
    response.setHeader("Access-Control-Expose-Headers", "Retry-After");
    response.end();
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  const { port } = server.address() as AddressInfo;
  // The page's own address leads to the test server.
  globalThis.fetch = (_url, init) => realFetch(`http://127.0.0.1:${port}/`, init);
});

afterEach(() => {
  globalThis.fetch = realFetch;
  server.close();
});

it("asks until the setup has ended, then loads the page once", async () => {
  let loads = 0;
  await waitUntilReady(0.01, () => (loads += 1));
  expect([asked, loads]).toEqual([3, 1]);
});
