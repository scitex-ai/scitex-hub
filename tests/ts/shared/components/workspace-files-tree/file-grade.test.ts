/**
 * The file tree's "Grade" submenu: it sets which AI may receive a file or
 * folder through hub.files.grade, and a read-only tree never offers it.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  callGrade,
  fileId,
  gradeBadge,
  gradeOfAction,
  gradeUrl,
} from "@/components/workspace-files-tree/_FileGrade";
import { buildFileMenuItems } from "@/components/workspace-files-tree/_handlers/ContextMenuItems";
import { filterReadOnlyMenu } from "@/components/workspace-files-tree/_ReadOnly";
import {
  ContextMenuHandler,
  addClasses,
} from "@/components/workspace-files-tree/_handlers/ContextMenuHandler";
import { THREE, forgetPageLevels, statePageLevels } from "../../grade-levels-page";

beforeEach(() => statePageLevels(THREE, "internal"));

afterEach(() => {
  forgetPageLevels();
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

function gradeSubmenu(items = buildFileMenuItems(1, true, "data", false, false, false)) {
  return items.find((item) => item.label === "Grade");
}

describe("file grade menu", () => {
  it("offers the three grades for a file or folder", () => {
    const actions = gradeSubmenu()?.children?.map((child) => child.action);

    expect(actions).toEqual(["grade-public", "grade-internal", "grade-confidential"]);
  });

  it("is not offered in a read-only tree", () => {
    const items = filterReadOnlyMenu(
      buildFileMenuItems(1, false, "notes.md", false, false, false),
    );

    expect(gradeSubmenu(items)).toBeUndefined();
  });

  it("reads only real grades from an action", () => {
    expect([gradeOfAction("grade-confidential"), gradeOfAction("grade-secret")]).toEqual([
      "confidential",
      null,
    ]);
  });

  it("writes a path's slashes as tildes in the file id", () => {
    expect([fileId("/sources/interviews/"), gradeUrl("data/raw.csv")]).toEqual([
      "sources~interviews",
      "/api/v1/hub/files/data~raw.csv/grade",
    ]);
  });

  it("posts the project and grade to hub.files.grade", async () => {
    const fetchMock = vi.fn(async () => ({
      ok: true,
      statusText: "OK",
      json: async () => ({ data: { grade: "confidential" } }),
    }));
    vi.stubGlobal("fetch", fetchMock);

    const answer = await callGrade("alice/lab", "sources", "confidential");

    expect([
      fetchMock.mock.calls[0][0],
      JSON.parse((fetchMock.mock.calls[0] as any)[1].body),
      answer.grade,
    ]).toEqual([
      "/api/v1/hub/files/sources/grade",
      { project: "alice/lab", grade: "confidential" },
      "confidential",
    ]);
  });

  it("marks only a grade someone chose, not the internal default", () => {
    expect([
      gradeBadge("internal", false),
      gradeBadge(undefined, true),
      gradeBadge("confidential", true).includes('data-grade="confidential"'),
    ]).toEqual(["", "", true]);
  });

  it("keeps the words of a badge", () => {
    const titles = [
      gradeBadge("public", false),
      gradeBadge("public", true),
      gradeBadge("confidential", false),
      gradeBadge("confidential", true),
    ].map((html) => /title="([^"]*)"/.exec(html)?.[1]);

    expect(titles).toEqual([
      "Public: any AI may receive it",
      "Public: everything inside is public",
      "Confidential: only an AI cleared for confidential material receives it",
      "The highest grade inside is confidential. What counts is the grade of each file.",
    ]);
  });

  it("opens the right-click menu of a folder with its grade items", () => {
    // The screenshot check found the whole menu failing to open
    // (classList.add with two class names); build it in the page here.
    const handler = new ContextMenuHandler(
      () => {},
      () => false,
      () => true,
    );

    handler.show(10, 10, "sources", true);
    const grades = [
      ...document.querySelectorAll<HTMLElement>(".wft-context-menu .context-grade"),
    ].map((el) => el.classList.contains(`context-grade-${el.textContent?.trim().toLowerCase()}`));

    expect(grades).toEqual([true, true, true]);
  });

  it("shows a host's level name as text, never as HTML", () => {
    statePageLevels(
      THREE.map((level) => ({ ...level, name: "<img src=x>" })),
      "internal",
    );
    const handler = new ContextMenuHandler(
      () => {},
      () => false,
      () => true,
    );

    handler.show(10, 10, "sources", true);
    const menu = document.querySelector(".wft-context-menu");

    expect([menu?.querySelector("img"), menu?.textContent?.includes("<img src=x>")]).toEqual([
      null,
      true,
    ]);
  });

  it("adds every space-separated class name of an item", () => {
    const el = document.createElement("div");

    addClasses(el, " context-grade  context-grade-public ");

    expect([...el.classList]).toEqual(["context-grade", "context-grade-public"]);
  });
});
