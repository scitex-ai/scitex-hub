/**
 * The Start over dialog, on the real template (start_over_dialog.html with its
 * Django tags taken out): published things are not ticked, only ticked paths are
 * sent, and a newer file that stayed is named before the page reloads.
 */

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  type Plan,
  START_OVER_URL,
  StartOverDialog,
} from "@/components/workspace-files-tree/_StartOver";

const TEMPLATE = resolve(
  __dirname,
  "../../../../../templates/global_base_partials/start_over_dialog.html",
);
const PLAN: Plan = {
  goes: [
    { label: "Articles", edited: true, paths: ["out/articles"] },
    { label: "Runs", edited: false, paths: ["out/runs/1", "out/runs/2"] },
  ],
  published: [{ label: "Public", edited: false, paths: ["out/public"] }],
  stays: [{ path: "out/runs/3", label: "Runs", reason: "Only copy." }],
  others: ["data", "README.md"],
  others_count: 2,
  busy: "",
};

let reload: ReturnType<typeof vi.fn>;
let dialog: HTMLDialogElement;
let opened: StartOverDialog;

function boxes(): HTMLInputElement[] {
  return [...dialog.querySelectorAll<HTMLInputElement>("input")];
}

function part(name: string): HTMLElement {
  return dialog.querySelector<HTMLElement>(`[data-start-over="${name}"]`)!;
}

function answers(data: unknown, ok = true, detail = "") {
  const fetchMock = vi.fn(async () => ({
    ok,
    statusText: "",
    json: async () => ({ data, detail }),
  }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

beforeEach(() => {
  document.body.innerHTML = readFileSync(TEMPLATE, "utf8")
    .replace(/\{%\s*trans\s+(['"])(.*?)\1\s*%\}/g, "$2")
    .replace(/\{%.*?%\}/g, "")
    .replace(/\{\{.*?\}\}/g, "x");
  dialog = document.querySelector("dialog")!;
  reload = vi.fn();
  opened = new StartOverDialog(dialog, reload);
  opened.showPlan(PLAN);
});

afterEach(() => vi.unstubAllGlobals());

describe("start over dialog", () => {
  it("ticks what goes and leaves published things unticked", () => {
    expect([boxes().map((box) => box.checked), opened.ticked()]).toEqual([
      [true, true, false],
      ["out/articles", "out/runs/1", "out/runs/2"],
    ]);
  });

  it("says which corrections by hand go, and why something stays", () => {
    const hints = [...dialog.querySelectorAll<HTMLElement>("[data-edited]")];
    expect([
      hints.map((hint) => hint.hidden),
      [...part("stays").children].map((line) => line.textContent),
    ]).toEqual([
      [false, true, true],
      ["Everything else in the project (2)data, README.md", "out/runs/3: Only copy."],
    ]);
  });

  it("sends exactly the ticked paths and reloads", async () => {
    const fetchMock = answers({});
    boxes()[1].checked = false;
    boxes()[2].checked = true;

    await opened.start();

    const [url, init] = fetchMock.mock.calls[0] as any;
    expect([url, JSON.parse(init.body).paths, reload.mock.calls.length]).toEqual([
      START_OVER_URL,
      ["out/articles", "out/public"],
      1,
    ]);
  });

  it("cannot be started with nothing ticked or while work runs", () => {
    const go = part("go") as HTMLButtonElement;
    const states = [go.disabled];
    boxes().forEach((box) => (box.checked = false));
    dialog.dispatchEvent(new Event("change"));
    states.push(go.disabled);
    opened.showPlan({ ...PLAN, busy: "Work is running." });
    states.push(go.disabled);
    expect([states, part("status").textContent]).toEqual([
      [false, true, true],
      "Work is running.",
    ]);
  });

  it("shows a refusal and does not reload", async () => {
    answers({}, false, "Everything is back in its place.");

    await opened.start();

    expect([part("status").textContent, reload.mock.calls.length]).toEqual([
      "This did not work: Everything is back in its place.",
      0,
    ]);
  });

  it("names what was put beside a newer file before it reloads", async () => {
    answers({
      beside: [{ label: "Articles", name: "v1.restored", put_at: "out/v1.restored" }],
      beside_count: 1,
    });

    await opened.bringBack("run-1");
    const before = reload.mock.calls.length;
    dialog.dispatchEvent(new Event("close"));

    expect([
      part("status").textContent!.includes("Articles: out/v1.restored"),
      before,
      reload.mock.calls.length,
    ]).toEqual([true, 0, 1]);
  });

  it("folds the long list and leaves out what follows when nothing goes", () => {
    const open = part("stays").querySelector("details")!.open;
    const before = part("after").hidden;
    opened.showPlan({ ...PLAN, goes: [], published: [] });
    expect([open, before, part("after").hidden, part("goes").textContent]).toEqual([
      false,
      false,
      true,
      "Nothing. Only what apps that support this have made can be taken away.",
    ]);
  });

  it("shows a file name as text, never as HTML", () => {
    opened.showPlan({
      ...PLAN,
      stays: [{ path: "<img src=x>", label: "", reason: "r" }],
    });
    expect(dialog.querySelector("img")).toBeNull();
  });
});
