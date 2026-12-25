/**
 * Opening a file on a project page keeps the project and path in the URL.
 *
 * Site audit 2026-09-14 (D12): a shared /<owner>/<slug>/blob/<path> link was
 * rewritten to /apps/<owner>/ as soon as the file opened (the owner segment
 * was taken for a module name), losing the project and the path.
 */

import { describe, it, expect } from "vitest";

import { buildNavUrl } from "@/_app-nav-url";

describe("in-app navigation URL", () => {
  it("keeps a blob deep link's path when its file opens", () => {
    // Arrange
    const loc = { pathname: "/alice/study/blob/docs/AGENTS.md", search: "" };
    const state = { module: "alice", file: "docs/AGENTS.md" };
    // Act
    const url = buildNavUrl(loc, state, "/alice/study/");
    // Assert
    expect(url).toBe("/alice/study/blob/docs/AGENTS.md");
  });

  it("points the URL at the file opened from the project tree", () => {
    // Arrange
    const loc = { pathname: "/alice/study/", search: "" };
    const state = { module: "alice", file: "data/plot 1.csv" };
    // Act
    const url = buildNavUrl(loc, state, "/alice/study/");
    // Assert
    expect(url).toBe("/alice/study/blob/data/plot%201.csv");
  });

  it("never rewrites a project page to an /apps/<owner>/ URL", () => {
    // Arrange
    const loc = { pathname: "/alice/study/tree/main/docs", search: "" };
    const state = { module: "alice" };
    // Act
    const url = buildNavUrl(loc, state, "/alice/study/");
    // Assert
    expect(url).toBe("/alice/study/tree/main/docs");
  });

  it("keeps My Projects on its canonical route", () => {
    // Arrange
    const loc = { pathname: "/apps/my-projects/", search: "" };
    const state = { module: "my_projects", file: "README.md" };
    // Act
    const url = buildNavUrl(loc, state, "/alice/study/");
    // Assert
    expect(url).toBe("/apps/my-projects/");
  });

  it("keeps Public Projects on its canonical route", () => {
    const loc = { pathname: "/apps/public-projects/", search: "" };
    const state = { module: "public_projects" };

    expect(buildNavUrl(loc, state, null)).toBe("/apps/public-projects/");
  });

  it("keeps the project and recipe when FigRecipe updates its history", () => {
    const loc = {
      pathname: "/apps/figrecipe/",
      search: "?project=alice/study&recipe=plots/chart.recipe.yaml",
    };

    expect(buildNavUrl(loc, { module: "figrecipe" }, null)).toBe(
      "/apps/figrecipe/?project=alice/study&recipe=plots/chart.recipe.yaml",
    );
  });

  it("carries the project but not the recipe when switching apps", () => {
    const loc = {
      pathname: "/apps/figrecipe/",
      search: "?project=alice/study&recipe=plots/chart.recipe.yaml",
    };

    expect(buildNavUrl(loc, { module: "writer" }, null)).toBe(
      "/apps/writer/?project=alice%2Fstudy",
    );
  });

  it("keeps the artifact query in workspace routes", () => {
    const loc = {
      pathname: "/apps/workspace/figrecipe/",
      search: "?project=alice/study&recipe=plots/chart.recipe.yaml",
    };

    expect(buildNavUrl(loc, { module: "figrecipe" }, null)).toBe(
      "/apps/workspace/figrecipe/?project=alice/study&recipe=plots/chart.recipe.yaml",
    );
  });

  it("keeps the report anchor while staying in the same app", () => {
    const loc = {
      pathname: "/apps/live-paper/",
      search: "?project=alice/study",
      hash: "#figure-2",
    };

    expect(buildNavUrl(loc, { module: "live-paper" }, null)).toBe(
      "/apps/live-paper/?project=alice/study#figure-2",
    );
  });

  it("keeps the workspace app and its recipe on the first history update", async () => {
    const url = "/apps/workspace/figrecipe/?project=alice/study&recipe=chart.recipe.yaml";
    const originalUrl = window.location.href;
    const originalState = window.history.state;
    window.history.replaceState(null, "", url);
    try {
      await import("@/app-navigation-history");
      window._appNav.replace({ file: "chart.recipe.yaml" });
      expect(window.location.pathname + window.location.search).toBe(url);
    } finally {
      window.history.replaceState(originalState, "", originalUrl);
    }
  });
});
