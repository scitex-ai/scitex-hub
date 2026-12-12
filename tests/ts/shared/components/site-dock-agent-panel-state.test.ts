/**
 * Agent panel — the remembered state and where the panel sits.
 */

import { describe, expect, it } from "vitest";

import {
  DEFAULT_STATE,
  DEFAULT_WIDTH,
  MAX_WIDTH,
  MIN_PAGE_WIDTH,
  MIN_WIDTH,
  clampWidth,
  pageName,
  panelMode,
  parseState,
  sheetAfterDrag,
  sheetHeight,
} from "@/components/_site-dock/agent-panel-state";

describe("agent panel state", () => {
  it("starts collapsed at the default width when nothing is remembered", () => {
    expect(parseState(null)).toEqual(DEFAULT_STATE);
  });

  it("reads back what was saved", () => {
    const saved = JSON.stringify({ open: true, width: 512, sheet: "tall" });
    expect(parseState(saved)).toEqual({ open: true, width: 512, sheet: "tall" });
  });

  it.each(["not json", "null", "[]", '{"open":"yes","width":"wide","sheet":3}'])(
    "falls back to the default for unreadable state %s",
    (raw) => {
      expect(parseState(raw)).toEqual(DEFAULT_STATE);
    },
  );

  it("sits beside the page on a wide screen and is a sheet on a narrow one", () => {
    expect([panelMode(1280), panelMode(1024), panelMode(1023), panelMode(390)]).toEqual([
      "side", "side", "sheet", "sheet",
    ]);
  });

  it("keeps the side width between its limits", () => {
    expect([clampWidth(100, 1920), clampWidth(5000, 1920), clampWidth(500, 1920)]).toEqual([
      MIN_WIDTH, MAX_WIDTH, 500,
    ]);
  });

  it("never squeezes the page below its minimum width", () => {
    const width = clampWidth(MAX_WIDTH, 1280);
    expect([width, 1280 - width]).toEqual([1280 - MIN_PAGE_WIDTH, MIN_PAGE_WIDTH]);
  });

  it("leaves the default width alone on a 1280 screen", () => {
    expect(clampWidth(DEFAULT_WIDTH, 1280)).toBe(DEFAULT_WIDTH);
  });

  it("peek leaves most of a phone screen to the page; tall leaves its top bar", () => {
    const peek = sheetHeight("peek", 844);
    const tall = sheetHeight("tall", 844);
    expect([peek, peek / 844 < 0.35, tall, 844 - tall >= 64]).toEqual([
      253, true, 726, true,
    ]);
  });

  it("a short phone still gets a usable peek", () => {
    expect(sheetHeight("peek", 568)).toBe(216);
  });

  it("dragging up grows the sheet, down shrinks it and then hides it", () => {
    expect([
      sheetAfterDrag("peek", -80),
      sheetAfterDrag("tall", 80),
      sheetAfterDrag("peek", 80),
      sheetAfterDrag("peek", 10),
      sheetAfterDrag("tall", -10),
    ]).toEqual(["tall", "peek", "collapsed", "peek", "tall"]);
  });

  it.each([
    ["first-study · SciTeX", "first-study"],
    ["Writer - SciTeX Cloud", "Writer"],
    ["SciTeX | Live Paper", "Live Paper"],
    ["first-study · Live Paper (dev)", "first-study · Live Paper"],
    ["first-study (dev)", "first-study"],
    ["SciTeX", "Chat"],
    ["", "Chat"],
  ])("names the page from the title %s", (title, expected) => {
    expect(pageName(title, "Chat")).toBe(expected);
  });

  it("shortens a long page name", () => {
    const name = pageName("A very long manuscript title that keeps going on", "Chat");
    expect([name.length <= 32, name.endsWith("…")]).toEqual([true, true]);
  });
});
