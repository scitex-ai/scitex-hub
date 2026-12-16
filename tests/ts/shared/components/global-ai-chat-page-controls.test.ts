/**
 * The agent panel tells the assistant which tabs and buttons the page under it
 * really has (rehearsal 3: a model named five tabs that do not exist).
 */

import { describe, expect, it } from "vitest";

import { withPageContext } from "@/components/_global-ai-chat/chat-request";
import {
  MAX_CONTROLS,
  pageControls,
  parentPageControls,
} from "@/components/_global-ai-chat/page-controls";

function page(html: string): Document {
  return new DOMParser().parseFromString(`<body>${html}</body>`, "text/html");
}

describe("page controls", () => {
  it("lists the visible tabs and main buttons once each, trimmed", () => {
    // Arrange
    const doc = page(`
      <div role="tablist">
        <button role="tab"> アンケート </button>
        <button role="tab">記事</button>
        <button role="tab" hidden>隠し</button>
      </div>
      <main><button>記事</button><button aria-label="Upload"></button></main>
      <footer><button>outside main</button></footer>`);

    // Act
    const labels = pageControls(doc);

    // Assert
    expect(labels).toEqual(["アンケート", "記事", "Upload"]);
  });

  it("keeps at most the limit", () => {
    // Arrange
    const tabs = Array.from({ length: 30 }, (_, i) => `<a role="tab">t${i}</a>`);

    // Act
    const labels = pageControls(page(tabs.join("")));

    // Assert
    expect(labels.length).toBe(MAX_CONTROLS);
  });

  it("is empty when the chat is not inside another page", () => {
    // Arrange: the test window is its own parent.

    // Act
    const labels = parentPageControls(window);

    // Assert
    expect(labels).toEqual([]);
  });

  it("goes into the request context of the agent panel", () => {
    // Arrange
    const context = {};

    // Act
    withPageContext(context, "a/b", [], "?embed=1&ctx_path=/apps/seri/&ctx_title=SERI");

    // Assert
    expect(context).toMatchObject({ ctx_path: "/apps/seri/", page_controls: [] });
  });
});

describe("app content tabs", () => {
  it("reads the shared content tabs (links with aria-selected) as controls", () => {
    // Arrange
    const doc = page(`
      <nav><a class="stx-content-tabs__tab" href="#magazine" aria-selected="true">記事</a>
      <a class="stx-content-tabs__tab" href="#survey" aria-selected="false">アンケート用紙から</a></nav>`);

    // Act
    const labels = pageControls(doc);

    // Assert
    expect(labels).toEqual(["記事", "アンケート用紙から"]);
  });
});
