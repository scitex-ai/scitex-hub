/**
 * Settings > General: a rename that changes the URL asks first, in the
 * page's language, and marks the form confirmed (settings_rename.ts).
 */

import { afterEach, describe, expect, it, vi } from "vitest";

import {
  renameQuestion,
  slugFor,
  wireRenameConfirm,
} from "@project_app/projects/settings_rename";

function form(name: string): HTMLFormElement {
  document.body.innerHTML = `<form id="settingsForm">
    <input name="name" value="${name}"
      data-rename-current-name="seri-survey-demo"
      data-rename-current-slug="seri-survey-demo"
      data-rename-owner="alice"
      data-msg-confirm-rename="「{name}」に変更しますか？"
      data-msg-confirm-rename-detail="/{owner}/{old}/ → /{owner}/{slug}/" />
    <input type="hidden" name="rename_confirmed" data-rename-confirmed />
    <button type="submit" name="action" value="update_general">Save</button>
  </form>`;
  const el = document.querySelector<HTMLFormElement>("form")!;
  wireRenameConfirm(el);
  return el;
}

function submit(el: HTMLFormElement): boolean {
  const button = el.querySelector<HTMLButtonElement>("button")!;
  const event = new SubmitEvent("submit", { cancelable: true, submitter: button });
  return el.dispatchEvent(event);
}

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = "";
});

describe("rename confirm", () => {
  it("names the slug the server will give", () => {
    expect([slugFor("seri-demo"), slugFor("My Survey 2"), slugFor("Ünïcode")]).toEqual(
      ["seri-demo", "my-survey-2", "unicode"],
    );
  });

  it("fills the translated question", () => {
    const input = form("seri-demo").querySelector<HTMLInputElement>("input")!;
    expect(renameQuestion(input, "seri-demo")).toBe(
      "「seri-demo」に変更しますか？\n\n/alice/seri-survey-demo/ → /alice/seri-demo/",
    );
  });

  it("confirmed: the form goes with rename_confirmed=1", () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const el = form("seri-demo");
    const sent = submit(el);
    const flag = el.querySelector<HTMLInputElement>("[data-rename-confirmed]")!;
    expect([sent, flag.value]).toEqual([true, "1"]);
  });

  it("declined: the form is not sent", () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    expect(submit(form("seri-demo"))).toBe(false);
  });

  it("same URL name: no question", () => {
    const confirm = vi.spyOn(window, "confirm");
    const sent = submit(form("Seri-Survey-Demo"));
    expect([sent, confirm.mock.calls.length]).toEqual([true, 0]);
  });
});
