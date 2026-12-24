/**
 * Markdown renders as markdown, and the render is sanitised.
 *
 * Site audit 2026-09-14 (D12): AGENTS.md showed as raw markdown. The viewer
 * now opens .md rendered (with a Raw toggle). Files come from other people's
 * public projects too, so the renderer must never pass their HTML through.
 */

import { describe, it, expect } from "vitest";

import { renderMarkdown } from "@/components/workspace-viewer/_MarkdownPreview";

describe("markdown preview", () => {
  it("renders a heading as a heading", () => {
    // Arrange
    const source = "# dotfiles";
    // Act
    const html = renderMarkdown(source, "1");
    // Assert
    expect(html).toContain('<h1 class="md-heading">dotfiles</h1>');
  });

  it("does not pass raw HTML through", () => {
    // Arrange
    const source = '<img src="x" onerror="alert(1)">';
    // Act
    const html = renderMarkdown(source, "1");
    // Assert
    expect(html).not.toContain("<img");
  });

  it("does not emit a javascript: link", () => {
    // Arrange
    const source = "[click](javascript:alert(1))";
    // Act
    const html = renderMarkdown(source, "1");
    // Assert
    expect(html).not.toContain('href="javascript:');
  });

  it("escapes HTML inside inline text", () => {
    // Arrange
    const source = "see **<script>alert(1)</script>**";
    // Act
    const html = renderMarkdown(source, "1");
    // Assert
    expect(html).not.toContain("<script>");
  });

  it.each([
    ["| `scripts/analyze_sample_out/` | x |\n|---|---|", "scripts/analyze_sample_out/"],
    ["`a*b*c` and `**d**`", ">a*b*c<"],
    ["`__init__.py`", ">__init__.py<"],
    ["`[x](y)`", ">[x](y)<"],
    ["see analyze_sample_out here", "analyze_sample_out"],
  ])("shows %s as it is written", (source, shown) => {
    // Arrange
    const project = "1";
    // Act
    const html = renderMarkdown(source, project);
    // Assert
    expect(html).toContain(shown);
  });

  it("still renders emphasis between words", () => {
    // Arrange
    const source = "a _soft_ and __hard__ (_word_)";
    // Act
    const html = renderMarkdown(source, "1");
    // Assert
    expect(html).toBe(
      "<p>a <em>soft</em> and <strong>hard</strong> (<em>word</em>)</p>",
    );
  });

  it("escapes HTML inside inline code", () => {
    // Arrange
    const source = "`<script>alert(1)</script>`";
    // Act
    const html = renderMarkdown(source, "1");
    // Assert
    expect(html).not.toContain("<script>");
  });

  it.each([
    ["a wrapped paragraph", "one\ntwo\n\nthree", "<p>one two</p>\n\n<p>three</p>"],
    ["a wrapped list item", "- one\n  two", '<li class="md-list-item">one two</li>'],
    ["a wrapped quote", "> one\n> two", '<blockquote class="md-blockquote">one two</blockquote>'],
    ["bold text over a line end", "**one\ntwo**", "<p><strong>one two</strong></p>"],
    ["a wanted line break", "one  \ntwo", "<p>one<br>two</p>"],
    ["Windows line ends", "one\r\ntwo", "<p>one two</p>"],
  ])("renders %s as one", (_name, source, expected) => {
    // Arrange
    const projectId = "1";
    // Act
    const html = renderMarkdown(source, projectId);
    // Assert
    expect(html).toBe(expected);
  });

  it("writes a paragraph before the table that follows it", () => {
    // Arrange
    const source = "one\n| a | b |\n|---|---|\n| 1 | 2 |";
    // Act
    const html = renderMarkdown(source, "1");
    // Assert
    expect(html).toMatch(/^<p>one<\/p>\n<table/);
  });
});
