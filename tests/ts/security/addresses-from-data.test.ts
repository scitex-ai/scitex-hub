/** Addresses that come from data open web pages and pages of this site; others are shown as text. */
import { describe, expect, it } from "vitest";
import { safeImageUrl, safeLinkUrl } from "@/utils/safe-url";
import { showMediaOverlay, handleOscEscapes } from "@/components/_global-ai-chat/console-osc-handler";
import { runUIActions } from "@/components/ui-action/index";

const OPENED = [
  "https://example.com/a?b=c#d",
  "http://example.com/",
  "/apps/writer/",
  "figures/one.png",
  "#section",
  "?page=2",
];
const NOT_OPENED = [
  "javascript:void(window.ran=1)",
  "JaVaScRiPt:void(window.ran=1)",
  " \u0001javascript:void(window.ran=1)",
  "java\tscript:void(window.ran=1)",
  "java\nscript:void(window.ran=1)",
  "vbscript:x",
  "data:text/html,<b>x</b>",
  "file:///etc/hosts",
  "",
];
const SVG = "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg'/>";
const PNG = "data:image/png;base64,iVBORw0KGgo=";

describe("which addresses are opened", () => {
  it.each(OPENED)("opens %s", (url) => {
    expect([safeLinkUrl(url), safeImageUrl(url)]).toEqual([url, url]);
  });
  it.each(NOT_OPENED)("does not open %j", (url) => {
    expect([safeLinkUrl(url), safeImageUrl(url)]).toEqual([null, null]);
  });
  it.each([undefined, null, 1, {}])("does not open the value %j", (value) => {
    expect([safeLinkUrl(value), safeImageUrl(value)]).toEqual([null, null]);
  });
  it("shows inline bitmaps and blobs as images only", () => {
    const blob = "blob:http://localhost/1";
    expect([
      safeImageUrl(PNG), safeImageUrl(blob), safeImageUrl(SVG),
      safeLinkUrl(PNG), safeLinkUrl(blob),
    ]).toEqual([PNG, blob, null, null, null]);
  });
});

describe("a picture or file named by the terminal", () => {
  const shown = (ref: { type: string; path: string; url?: string }) => {
    const container = document.createElement("div");
    showMediaOverlay(ref, container);
    return container.querySelector(".scitex-terminal-media-overlay")!;
  };

  it.each(NOT_OPENED.filter(Boolean))("shows %j as text", (url) => {
    for (const type of ["image", "file"]) {
      const overlay = shown({ type, path: "a.pdf", url });
      expect([overlay.querySelector("a, img"), overlay.querySelector("span")?.textContent]).toEqual([null, url]);
    }
  });

  it("still links a file and shows a picture", () => {
    expect([
      shown({ type: "file", path: "out/a.pdf" }).querySelector("a")?.getAttribute("href"),
      shown({ type: "image", path: "a.png", url: "/f/a.png" }).querySelector("img")?.getAttribute("src"),
    ]).toEqual(["out/a.pdf", "/f/a.png"]);
  });

  it("applies to the terminal's own output", () => {
    const container = document.createElement("div");
    const ref = btoa(JSON.stringify({ type: "file", path: "javascript:void(0)" }));
    const rest = handleOscEscapes(`a\x1b]9998;media:${ref}\x07b`, container);
    expect([rest, container.querySelector("a"), container.querySelector("span")?.textContent])
      .toEqual(["ab", null, "javascript:void(0)"]);
  });
});

describe("a navigation step", () => {
  it("opens an address on this page and leaves other kinds alone", async () => {
    window.location.hash = "";
    await runUIActions({ steps: [{ action: "navigate", url: "#opened" }], delay_ms: 0 }, "ai");
    await runUIActions({ steps: [{ action: "navigate", url: "javascript:void(window.ran=1)" }], delay_ms: 0 }, "ai");
    expect([window.location.hash, (window as { ran?: number }).ran]).toEqual(["#opened", undefined]);
  });
});
