/**
 * A composite step (SERI's build: find → register → read → figures → write)
 * shows its own sub-steps right under the step's tag.
 */

import { describe, expect, it } from "vitest";

import {
  appendSubSteps,
  appendToolTags,
  markToolStatus,
} from "@/components/_global-ai-chat/tool-tags";

describe("sub-steps under a step's tag", () => {
  it("lists label, status and seconds in order after the tag", () => {
    // Arrange
    const msgEl = document.createElement("div");
    appendToolTags(msgEl, ["Build the article"]);
    markToolStatus(msgEl, "Build the article", "ok", 4200);

    // Act
    const list = appendSubSteps(msgEl, "Build the article", [
      { label: "find", seconds: 0.4, status: "ok" },
      { label: "register", seconds: 1, status: "ok" },
      { label: "figures", status: "failed" },
      { label: "" },
    ]);

    // Assert
    const tag = msgEl.querySelector(".stx-shell-ai-tool-tag");
    expect([
      tag?.nextElementSibling === list,
      [...(list?.querySelectorAll("li") ?? [])].map((li) => li.textContent),
      list?.querySelector('li[data-status="failed"]')?.textContent,
    ]).toEqual([
      true,
      ["find · done 0.4 s", "register · done 1.0 s", "figures · failed"],
      "figures · failed",
    ]);
  });

  it("adds nothing without a tag or without steps", () => {
    const msgEl = document.createElement("div");
    appendToolTags(msgEl, ["Other"]);
    expect([
      appendSubSteps(msgEl, "Missing", [{ label: "find" }]),
      appendSubSteps(msgEl, "Other", []),
      msgEl.querySelectorAll(".stx-shell-ai-substeps").length,
    ]).toEqual([null, null, 0]);
  });
});

describe("a step still running when the pane stops waiting", () => {
  it("shows the server's still-working sentence, never a failure", () => {
    // Arrange
    const msgEl = document.createElement("div");
    appendToolTags(msgEl, ["Extract"]);

    // Act
    markToolStatus(
      msgEl,
      "Extract",
      "running",
      120000,
      "まだ処理中です（120 秒経過）。終わったら結果を表示します。",
    );

    // Assert
    const tag = msgEl.querySelector<HTMLElement>(".stx-shell-ai-tool-tag");
    expect([tag?.dataset.status, tag?.textContent]).toEqual([
      "running",
      "Extract · まだ処理中です（120 秒経過）。終わったら結果を表示します。",
    ]);
  });
});

describe("a SciTeX container tool names the image it ran on", () => {
  it("adds the image after the status, and keeps it as data", () => {
    // Arrange
    const msgEl = document.createElement("div");
    appendToolTags(msgEl, ["figrecipe_plt_plot"]);

    // Act
    markToolStatus(
      msgEl,
      "figrecipe_plt_plot",
      "ok",
      1500,
      undefined,
      "sandbox-20261201_090000 (pinned)",
    );

    // Assert
    const tag = msgEl.querySelector<HTMLElement>(".stx-shell-ai-tool-tag");
    expect([tag?.textContent, tag?.dataset.image]).toEqual([
      "figrecipe_plt_plot · done 1.5 s · image: sandbox-20261201_090000 (pinned)",
      "sandbox-20261201_090000 (pinned)",
    ]);
  });
});
