/** A Shift_JIS table opens in the viewer, from a server that answers like the Hub. */
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";

import { afterEach, beforeEach, expect, it } from "vitest";

import { configureApiEndpoint } from "@/components/workspace-viewer/_file-loader";
import { CsvViewer } from "@/components/workspace-viewer/viewers/CsvViewer";

// "年齢,計\n０歳,12\n" in cp932
const TABLE = Buffer.from("944e97ee2c8c760a824f8dce2c31320a", "hex");
let server: Server;

beforeEach(async () => {
  // Only the raw address gives a file that is not UTF-8; the text one refuses it.
  server = createServer((request, response) => {
    const raw = new URL(request.url!, "http://hub").searchParams.get("raw") === "true";
    response.writeHead(raw ? 200 : 400, {
      "Content-Type": raw ? "text/csv" : "application/json",
      "Access-Control-Allow-Origin": "*",
    });
    response.end(raw ? TABLE : '{"error": "Binary file cannot be edited"}');
  });
  await new Promise<void>((ready) => server.listen(0, "127.0.0.1", ready));
  const { port } = server.address() as AddressInfo;
  configureApiEndpoint(`http://127.0.0.1:${port}/`);
});

afterEach(() => {
  configureApiEndpoint("/api/workspace/file-content/");
  server.close();
});

it("shows the Japanese headings and names the encoding", async () => {
  // Arrange
  const box = document.createElement("div");
  document.body.replaceChildren(box);
  // Act
  await new CsvViewer().render(box, "ages.csv", "1");
  // Assert
  expect([box.textContent!.includes("年齢"), box.querySelector(".ws-viewer-encoding")?.textContent]).toEqual([true, "Shift_JIS"]);
});
