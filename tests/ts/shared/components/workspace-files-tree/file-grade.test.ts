/**
 * The file tree's "Grade" submenu: it sets which AI may receive a file or
 * folder through hub.files.grade, and a read-only tree never offers it.
 */

import { afterEach, describe, expect, it, vi } from "vitest";

import {
  callGrade,
  fileId,
  gradeBadge,
  gradeOfAction,
  gradeUrl,
} from "@/components/workspace-files-tree/_FileGrade";
import { buildFileMenuItems } from "@/components/workspace-files-tree/_handlers/ContextMenuItems";
import { filterReadOnlyMenu } from "@/components/workspace-files-tree/_ReadOnly";

afterEach(() => {
  vi.unstubAllGlobals();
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
});
