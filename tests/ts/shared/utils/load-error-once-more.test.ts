/**
 * load-error-banner.ts: a file of our own that got lost while the page starts
 * is loaded once more (the page loads itself again) before the banner comes.
 *
 * jsdom does not navigate, so "loaded again" shows as: the time was noted and
 * no banner was shown. Real DOM events, a fresh module per test.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";

const KEY = "stx:load-error:reloaded-at";

async function page(method: string): Promise<void> {
  vi.resetModules();
  document.body.innerHTML = `<template id="stx-load-error-strings" data-method="${method}"></template>`;
  await import("@/utils/load-error-banner");
}

function loseFile(src: string): void {
  const script = document.createElement("script");
  script.setAttribute("src", src);
  // Not attached through src loading: the event is what a browser sends.
  document.body.append(script);
  script.dispatchEvent(new Event("error"));
}

const outcome = () => ({
  again: window.sessionStorage.getItem(KEY) !== null,
  banner: document.getElementById("stx-load-error-banner") !== null,
});

describe("load once more before the banner", () => {
  beforeEach(() => window.sessionStorage.clear());

  it("loads the page again when a file of our own is lost", async () => {
    await page("GET");
    loseFile("/static/vite/app-abc.js");
    expect(outcome()).toEqual({ again: true, banner: false });
  });

  it("shows the banner when that did not help", async () => {
    window.sessionStorage.setItem(KEY, String(Date.now()));
    await page("GET");
    loseFile("/static/vite/app-abc.js");
    expect(outcome().banner).toBe(true);
  });

  it("never sends a form twice", async () => {
    await page("POST");
    loseFile("/static/vite/app-abc.js");
    expect(outcome()).toEqual({ again: false, banner: true });
  });

  it("does not take away what the user has begun to type", async () => {
    await page("GET");
    document.dispatchEvent(new Event("input", { bubbles: true }));
    loseFile("/static/vite/app-abc.js");
    expect(outcome()).toEqual({ again: false, banner: true });
  });

  it("does not load again for a file of another server", async () => {
    await page("GET");
    loseFile("https://elsewhere.example/lib.js");
    expect(outcome()).toEqual({ again: false, banner: true });
  });
});
