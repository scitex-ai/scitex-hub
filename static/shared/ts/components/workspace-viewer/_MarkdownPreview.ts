/**
 * MarkdownPreview - Rich markdown renderer for the workspace viewer.
 *
 * Renders markdown with:
 * - Inline images (resolved via project file API)
 * - Expandable cards (<details> blocks)
 * - Audio/video players (links to media files)
 * - Tables (standard markdown tables)
 * - Syntax-highlighted code blocks
 *
 * SANITISED: files come from any project a reader can open, including other
 * people's public projects, so the source is untrusted. Every piece of text is
 * HTML-escaped BEFORE markdown syntax is turned into tags; raw HTML in the
 * source is shown as text, never injected; link and media URLs are limited to
 * http(s), mailto, in-page anchors and project-relative paths (no
 * javascript:, vbscript: or data: other than data:image).
 */

/** Decode the entities escapeHtml introduced, to inspect a URL's scheme. */
function unescapeHtml(text: string): string {
  return text
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&amp;/g, "&");
}

/**
 * True when a (decoded) URL is safe to put in href/src: no script-capable
 * scheme. Control characters and whitespace are stripped first, as browsers
 * do, so "java\tscript:" cannot slip through.
 */
export function isSafeUrl(url: string, allowDataImage = false): boolean {
  const compact = url.replace(/[\u0000-\u0020\u007f]+/g, "").toLowerCase();
  const scheme = compact.match(/^([a-z][a-z0-9+.-]*):/);
  if (!scheme) return true; // relative path, #anchor, //host
  if (["http", "https", "mailto"].includes(scheme[1])) return true;
  return allowDataImage && /^data:image\/(png|jpe?g|gif|webp);/.test(compact);
}

/** Build a URL for a project file (image, audio, video). */
function resolveFileUrl(src: string, projectId: string): string {
  // Already absolute or external URL — leave as-is
  if (
    src.startsWith("http://") ||
    src.startsWith("https://") ||
    src.startsWith("data:")
  ) {
    return src;
  }
  const params = new URLSearchParams();
  if (projectId) params.set("project_id", projectId);
  params.set("raw", "true");
  return `/api/workspace/file-content/${src}?${params.toString()}`;
}

/** Check if a URL points to an audio file. */
function isAudioUrl(url: string): boolean {
  return /\.(mp3|wav|ogg|flac|aac|m4a)(\?|$)/i.test(url);
}

/** Check if a URL points to a video file. */
function isVideoUrl(url: string): boolean {
  return /\.(mp4|webm|ogv|mov|avi)(\?|$)/i.test(url);
}

/** Escape HTML special characters. */
function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/**
 * Render markdown to HTML with rich media support.
 * Uses a simple line-by-line parser (no external dependencies).
 */
export function renderMarkdown(markdown: string, projectId: string): string {
  const lines = markdown.split(/\r?\n/);
  const html: string[] = [];
  let inCodeBlock = false;
  let codeLanguage = "";
  let codeLines: string[] = [];
  let inTable = false;
  let tableRows: string[] = [];
  // The paragraph, list item or quote being read: its lines, and how it is
  // written out. A line break in the source is a space, as on any Markdown
  // page; two spaces or a backslash at the end of a line make a real one.
  let blockLines: string[] = [];
  let writeBlock = paragraph;

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];

    // Code blocks
    if (line.startsWith("```")) {
      if (inCodeBlock) {
        html.push(renderCodeBlock(codeLines.join("\n"), codeLanguage));
        codeLines = [];
        codeLanguage = "";
        inCodeBlock = false;
      } else {
        flushTable();
        flushBlock();
        codeLanguage = line.slice(3).trim();
        inCodeBlock = true;
      }
      continue;
    }

    if (inCodeBlock) {
      codeLines.push(line);
      continue;
    }

    // Table rows
    if (line.trim().startsWith("|") && line.trim().endsWith("|")) {
      flushBlock();
      tableRows.push(line);
      inTable = true;
      continue;
    } else if (inTable) {
      flushTable();
    }

    // Headings
    const headingMatch = line.match(/^(#{1,6})\s+(.+)$/);
    if (headingMatch) {
      flushBlock();
      const level = headingMatch[1].length;
      const text = renderInline(headingMatch[2], projectId);
      html.push(`<h${level} class="md-heading">${text}</h${level}>`);
      continue;
    }

    // Horizontal rule
    if (/^(-{3,}|_{3,}|\*{3,})$/.test(line.trim())) {
      flushBlock();
      html.push("<hr>");
      continue;
    }

    // Raw HTML is NOT passed through (see the header): it falls through to a
    // paragraph below, where renderInline escapes it into visible text.

    // Empty line
    if (line.trim() === "") {
      flushBlock();
      html.push("");
      continue;
    }

    // List items
    const ulMatch = line.match(/^(\s*)[-*+]\s+(.+)$/);
    if (ulMatch) {
      startBlock(ulMatch[2], listItem);
      continue;
    }

    const olMatch = line.match(/^(\s*)\d+\.\s+(.+)$/);
    if (olMatch) {
      startBlock(olMatch[2], listItem);
      continue;
    }

    // Blockquote
    if (line.startsWith("> ")) {
      if (writeBlock === quote && blockLines.length) {
        blockLines.push(line.slice(2));
      } else {
        startBlock(line.slice(2), quote);
      }
      continue;
    }

    // Regular text: goes on with what was begun, or begins a paragraph.
    if (blockLines.length) {
      blockLines.push(line);
    } else {
      startBlock(line, paragraph);
    }
  }

  // Flush remaining
  if (inCodeBlock) {
    html.push(renderCodeBlock(codeLines.join("\n"), codeLanguage));
  }
  flushTable();
  flushBlock();

  return html.join("\n");

  function paragraph(text: string): string {
    return `<p>${text}</p>`;
  }

  function listItem(text: string): string {
    return `<li class="md-list-item">${text}</li>`;
  }

  function quote(text: string): string {
    return `<blockquote class="md-blockquote">${text}</blockquote>`;
  }

  function startBlock(line: string, write: (text: string) => string): void {
    flushBlock();
    blockLines = [line];
    writeBlock = write;
  }

  function flushBlock(): void {
    if (!blockLines.length) return;
    const text = blockLines
      .map((line) => line.trimStart())
      .join("\n")
      .trimEnd()
      .replace(/( {2,}|\\)?\n/g, (_, hard) => (hard ? "\n" : " "));
    html.push(writeBlock(renderInline(text, projectId).replace(/\n/g, "<br>")));
    blockLines = [];
  }

  function flushTable(): void {
    if (!inTable || tableRows.length === 0) return;
    html.push(renderTable(tableRows, projectId));
    tableRows = [];
    inTable = false;
  }
}

/** Render inline markdown (bold, italic, code, links, images). */
function renderInline(raw: string, projectId: string): string {
  // Escape the whole line first; markdown syntax survives escaping, so the
  // tags added below are the ONLY tags in the output.
  let text = escapeHtml(raw.replace(/\0/g, ""));

  // A finished tag leaves the line until the end, so the syntax read after it
  // never works inside its attributes.
  const tags: string[] = [];
  const tag = (html: string): string => `\0${tags.push(html) - 1}\0`;

  // Inline code: `code`. Read first: what is in it is shown as it is, a name
  // like `analyze_sample_out` as well.
  text = text.replace(/`([^`]+)`/g, (_, code: string) =>
    tag(`<code class="md-inline-code">${code}</code>`),
  );

  // Images: ![alt](src) — may render as audio/video player
  text = text.replace(
    /!\[([^\]]*)\]\(([^)\s]+)\)/g,
    (match, alt: string, src: string) => {
      const decoded = unescapeHtml(src);
      if (!isSafeUrl(decoded, true)) return match;
      const resolvedSrc = escapeHtml(resolveFileUrl(decoded, projectId));
      if (isAudioUrl(decoded)) {
        return tag(`<div class="md-player"><audio controls preload="metadata"><source src="${resolvedSrc}"></audio><span class="md-player-label">${alt || src}</span></div>`);
      }
      if (isVideoUrl(decoded)) {
        return tag(`<div class="md-player"><video controls preload="metadata" style="max-width:100%"><source src="${resolvedSrc}"></video></div>`);
      }
      return tag(`<img class="md-image" src="${resolvedSrc}" alt="${alt}" loading="lazy">`);
    },
  );

  // Links: [text](url)
  text = text.replace(
    /\[([^\]]+)\]\(([^)\s]+)\)/g,
    (match, label: string, href: string) => {
      const decoded = unescapeHtml(href);
      if (!isSafeUrl(decoded)) return match;
      // Media links rendered as players
      if (isAudioUrl(decoded)) {
        const resolvedHref = escapeHtml(resolveFileUrl(decoded, projectId));
        return `${tag(`<div class="md-player"><audio controls preload="metadata"><source src="${resolvedHref}"></audio><span class="md-player-label">`)}${label}</span></div>`;
      }
      if (isVideoUrl(decoded)) {
        const resolvedHref = escapeHtml(resolveFileUrl(decoded, projectId));
        return tag(`<div class="md-player"><video controls preload="metadata" style="max-width:100%"><source src="${resolvedHref}"></video></div>`);
      }
      return `${tag(`<a href="${href}" target="_blank" rel="noopener noreferrer">`)}${label}</a>`;
    },
  );

  // Bold: **text** or __text__
  text = text.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  text = text.replace(/(^|\W)__(.+?)__(?!\w)/g, "$1<strong>$2</strong>");

  // Italic: *text* or _text_
  text = text.replace(/\*(.+?)\*/g, "<em>$1</em>");
  text = text.replace(/(^|\W)_(.+?)_(?!\w)/g, "$1<em>$2</em>");

  // Strikethrough: ~~text~~
  text = text.replace(/~~(.+?)~~/g, "<del>$1</del>");

  return text.replace(/\0(\d+)\0/g, (_, index: string) => tags[Number(index)]);
}

/** Render a fenced code block. */
function renderCodeBlock(code: string, language: string): string {
  const langClass = language ? ` data-language="${escapeHtml(language)}"` : "";
  const langLabel = language
    ? `<span class="md-code-lang">${escapeHtml(language)}</span>`
    : "";
  return `<div class="md-code-block"${langClass}>${langLabel}<pre><code>${escapeHtml(code)}</code></pre></div>`;
}

/** Render a markdown table from pipe-delimited rows. */
function renderTable(rows: string[], projectId: string): string {
  if (rows.length === 0) return "";

  const parseRow = (row: string): string[] =>
    row
      .split("|")
      .slice(1, -1)
      .map((c) => c.trim());

  // Check if row 2 is a separator (---|----|---)
  const isSeparator = (row: string): boolean =>
    /^\|[\s:]*-{2,}[\s:]*(\|[\s:]*-{2,}[\s:]*)*\|$/.test(row.trim());

  const html: string[] = ['<table class="md-table">'];

  let headerDone = false;
  for (let i = 0; i < rows.length; i++) {
    if (isSeparator(rows[i])) {
      headerDone = true;
      continue;
    }
    const cells = parseRow(rows[i]);
    const tag = !headerDone ? "th" : "td";
    const rowTag = !headerDone ? "thead" : "";
    if (!headerDone) html.push("<thead>");
    html.push("<tr>");
    for (const cell of cells) {
      html.push(`<${tag}>${renderInline(cell, projectId)}</${tag}>`);
    }
    html.push("</tr>");
    if (!headerDone) {
      html.push("</thead><tbody>");
      headerDone = true;
    }
  }

  html.push("</tbody></table>");
  return html.join("");
}

/**
 * MarkdownPreviewPanel - manages a preview container that renders markdown.
 */
export class MarkdownPreviewPanel {
  private container: HTMLElement;
  private projectId: string = "";

  constructor(container: HTMLElement) {
    this.container = container;
  }

  setProjectId(id: string): void {
    this.projectId = id;
  }

  /** Render markdown content into the preview container. */
  render(content: string): void {
    this.container.innerHTML = "";
    const wrapper = document.createElement("div");
    wrapper.className = "md-preview-content";
    wrapper.innerHTML = renderMarkdown(content, this.projectId);
    this.container.appendChild(wrapper);
  }
}
