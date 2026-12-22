/**
 * A step's tag opens to its result or error, also after a reload.
 *
 * Run12 on dev (2026-12-22): four failed figure calls showed only
 * "figrecipe_plt_line · failed 34.4 s"; the error was nowhere, and after a
 * reload the tags were gone.
 */

import { describe, expect, it } from "vitest";

import { fillStoredMessage } from "@/components/_global-ai-chat/stored-message";
import {
  appendToolTags,
  markToolStatus,
} from "@/components/_global-ai-chat/tool-tags";

const ERROR = "FileNotFoundError: figures/a.png";

function failedTag(): HTMLElement {
  const msgEl = document.createElement("div");
  appendToolTags(msgEl, ["figrecipe_plt_line"]);
  markToolStatus(msgEl, "figrecipe_plt_line", "failed", 34400, undefined, undefined, ERROR);
  return msgEl;
}

describe("a step's tag with its detail", () => {
  it("opens to the error on click", () => {
    // Arrange
    const msgEl = failedTag();
    const tag = msgEl.querySelector<HTMLElement>(".stx-shell-ai-tool-tag")!;
    // Act
    tag.click();
    // Assert
    expect(msgEl.querySelector(".stx-shell-ai-tool-detail")?.textContent).toBe(ERROR);
  });

  it("closes again on a second click", () => {
    // Arrange
    const msgEl = failedTag();
    const tag = msgEl.querySelector<HTMLElement>(".stx-shell-ai-tool-tag")!;
    // Act
    tag.click();
    tag.click();
    // Assert
    expect(msgEl.querySelectorAll(".stx-shell-ai-tool-detail").length).toBe(0);
  });

  it("opens with the keyboard", () => {
    // Arrange
    const msgEl = failedTag();
    const tag = msgEl.querySelector<HTMLElement>(".stx-shell-ai-tool-tag")!;
    // Act
    tag.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter" }));
    // Assert
    expect(tag.getAttribute("aria-expanded")).toBe("true");
  });

  it("is no button without a detail", () => {
    // Arrange
    const msgEl = document.createElement("div");
    appendToolTags(msgEl, ["hub_files_get"]);
    // Act
    markToolStatus(msgEl, "hub_files_get", "ok", 60);
    // Assert
    expect(msgEl.querySelector(".stx-shell-ai-tool-tag")?.getAttribute("role")).toBeNull();
  });
});

describe("a saved message's tags after a reload", () => {
  it("keep the status line", () => {
    // Arrange
    const el = document.createElement("div");
    const steps = [{ name: "figrecipe_plt_line", status: "failed", duration_ms: 34400, detail: ERROR }];
    // Act
    fillStoredMessage(el, "assistant", "", steps);
    // Assert
    expect(el.querySelector(".stx-shell-ai-tool-tag")?.textContent).toBe(
      "figrecipe_plt_line · failed 34.4 s",
    );
  });

  it("still open to the error", () => {
    // Arrange
    const el = document.createElement("div");
    const steps = [{ name: "figrecipe_plt_line", status: "failed", detail: ERROR }];
    fillStoredMessage(el, "assistant", "", steps);
    // Act
    el.querySelector<HTMLElement>(".stx-shell-ai-tool-tag")!.click();
    // Assert
    expect(el.querySelector(".stx-shell-ai-tool-detail")?.textContent).toBe(ERROR);
  });

  it("still show a plain name saved before", () => {
    // Arrange
    const el = document.createElement("div");
    // Act
    fillStoredMessage(el, "assistant", "", ["seri_facts_lookup"]);
    // Assert
    expect(el.querySelector(".stx-shell-ai-tool-tag")?.textContent).toBe("seri_facts_lookup");
  });
});
