/**
 * A running step shows its seconds and what it does now; its end settles both.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  appendSubSteps,
  appendToolTags,
  markToolStatus,
  settleSubSteps,
  startToolClock,
} from "@/components/_global-ai-chat/tool-tags";

const NAME = "Write the issue";

function runningStep(): HTMLElement {
  const msgEl = document.createElement("div");
  document.body.appendChild(msgEl);
  appendToolTags(msgEl, [NAME]);
  startToolClock(msgEl, NAME);
  return msgEl;
}

const tagText = (msgEl: HTMLElement): string =>
  msgEl.querySelector(".stx-shell-ai-tool-tag")?.textContent ?? "";
const rows = (msgEl: HTMLElement): (string | null)[] =>
  [...msgEl.querySelectorAll(".stx-shell-ai-substeps li")].map((li) => li.textContent);

describe("a running step", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => {
    vi.useRealTimers();
    document.body.replaceChildren();
  });

  it("stays calm while it is short, then ticks", () => {
    const msgEl = runningStep();
    vi.advanceTimersByTime(2000);
    const early = tagText(msgEl);
    vi.advanceTimersByTime(10000);
    expect([early, tagText(msgEl)]).toEqual([NAME, `${NAME} · 12 s`]);
  });

  it("stops ticking when it ends", () => {
    const msgEl = runningStep();
    vi.advanceTimersByTime(5000);
    markToolStatus(msgEl, NAME, "ok", 5200);
    vi.advanceTimersByTime(5000);
    expect([tagText(msgEl), vi.getTimerCount()]).toEqual([`${NAME} · done 5.2 s`, 0]);
  });

  it("shows only the newest list of what it does", () => {
    const msgEl = runningStep();
    appendSubSteps(msgEl, NAME, [{ label: "read", status: "running" }]);
    appendSubSteps(msgEl, NAME, [
      { label: "read", status: "ok", seconds: 2 },
      { label: "draw", status: "running" },
    ]);
    expect(rows(msgEl)).toEqual(["read · done 2.0 s", "draw · running"]);
  });

  it("ends its last line with the step", () => {
    const msgEl = runningStep();
    appendSubSteps(msgEl, NAME, [{ label: "draw", status: "running" }]);
    markToolStatus(msgEl, NAME, "failed", 900);
    settleSubSteps(msgEl, NAME, "failed");
    expect(rows(msgEl)).toEqual(["draw · failed"]);
  });

  it("shows what it made in its own words at the end", () => {
    const msgEl = runningStep();
    markToolStatus(
      msgEl,
      NAME,
      "ok",
      5200,
      undefined,
      undefined,
      undefined,
      "The year in review",
    );
    expect(tagText(msgEl)).toBe("The year in review · done 5.2 s");
  });
});
