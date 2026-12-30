/**
 * The panel's conversation belongs to the project, so every page must name the
 * project the same way, however the link that opened the page wrote it.
 */

import { describe, expect, it } from "vitest";

import { fullProjectName } from "@/components/_site-dock/chat-float";

const PAGE = { activeProjectKey: "lab/genes", activeProjectId: "524" };

describe("fullProjectName", () => {
  it.each([
    ["the full name", "lab/genes", "lab/genes"],
    ["the short name", "genes", "lab/genes"],
    ["the number", "524", "lab/genes"],
    ["nothing: the page's project", null, "lab/genes"],
    ["another project", "lab/cells", "lab/cells"],
    ["another project's short name", "enes", "enes"],
  ])("from %s", (_case, named, expected) => {
    expect(fullProjectName(named, PAGE)).toBe(expected);
  });

  it("is absent where neither the link nor the page names a project", () => {
    expect(fullProjectName(null, {})).toBeUndefined();
  });
});
