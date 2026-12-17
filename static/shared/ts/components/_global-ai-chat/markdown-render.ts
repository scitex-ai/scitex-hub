/**
 * Markdown Renderer for AI Chat Messages
 * Uses marked.js (CDN-loaded) + bundled DOMPurify for safe HTML rendering.
 */

import DOMPurify from "dompurify";
import { appendSvgImage } from "@/utils/diagram-svg";

declare const marked: {
  parse: (src: string) => string;
  use: (opts: Record<string, unknown>) => void;
};

let _markedConfigured = false;

const PURIFY_CONFIG = {
  ALLOWED_TAGS: [
    "p",
    "br",
    "strong",
    "em",
    "code",
    "pre",
    "blockquote",
    "ul",
    "ol",
    "li",
    "a",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "img",
    "hr",
    "span",
    "del",
    "sup",
    "sub",
  ],
  ALLOWED_ATTR: [
    "href",
    "target",
    "rel",
    "src",
    "alt",
    "title",
    "class",
    "colspan",
    "rowspan",
  ],
};

/** Check if marked.js and DOMPurify are available */
function isAvailable(): boolean {
  return (
    typeof marked !== "undefined" &&
    typeof marked.parse === "function" &&
    typeof DOMPurify !== "undefined" &&
    typeof DOMPurify.sanitize === "function"
  );
}

/**
 * Linkify bare URLs in HTML that are not already inside <a> or <code> tags.
 * Handles http://, https://, and www. prefixed URLs.
 */
function linkifyUrls(html: string): string {
  // Match bare URLs not already inside href="..." or <a>...</a> or <code>
  // Strategy: split on existing tags, only linkify text nodes
  const URL_RE = /(?<![=">])\b(https?:\/\/[^\s<>"')\]]+|www\.[^\s<>"')\]]+)/gi;

  return html.replace(
    /(<[^>]+>)|([^<]+)/g,
    (_match: string, tag: string, text: string) => {
      if (tag) return tag; // preserve HTML tags as-is
      // Linkify bare URLs in text content
      return text.replace(URL_RE, (url: string) => {
        const href = url.startsWith("www.") ? `https://${url}` : url;
        return `<a href="${href}">${url}</a>`;
      });
    },
  );
}

/**
 * Runs of line breaks become one. (A CSS rule "br + br { display: none }"
 * did this before and also hid every break after the first one in a
 * paragraph, because sibling selectors skip the text between them.)
 */
export function collapseBreaks(html: string): string {
  return html.replace(/(?:<br\s*\/?>\s*){2,}/gi, "<br>");
}

/** Render markdown text to sanitized HTML string */
export function renderMarkdown(text: string): string {
  if (!text.trim()) return "";
  if (!isAvailable()) return escapeHtml(text);

  try {
    if (!_markedConfigured) {
      marked.use({ gfm: true, breaks: false });
      _markedConfigured = true;
    }
    const raw = marked.parse(text);
    const linked = linkifyUrls(raw);
    const html = DOMPurify.sanitize(collapseBreaks(linked), PURIFY_CONFIG);
    return html;
  } catch {
    return escapeHtml(text);
  }
}

/** Highlight code blocks after inserting markdown HTML into DOM */
export async function highlightCodeBlocks(container: HTMLElement): Promise<void> {
  const renders: Promise<void>[] = [];
  const hljs = (window as any).hljs;
  container.querySelectorAll<HTMLElement>("pre code").forEach((block) => {
    // Render mermaid code blocks as diagrams
    if (
      block.classList.contains("language-mermaid") ||
      block.classList.contains("mermaid")
    ) {
      renders.push(renderMermaidBlock(block));
      return;
    }
    // Render graphviz/dot code blocks as diagrams
    if (
      block.classList.contains("language-dot") ||
      block.classList.contains("language-graphviz")
    ) {
      renders.push(renderGraphvizBlock(block));
      return;
    }
    if (hljs) hljs.highlightElement(block);
  });
  await Promise.all(renders);
}

/** Render a mermaid code block as an SVG diagram inline */
async function renderMermaidBlock(block: HTMLElement): Promise<void> {
  const code = block.textContent?.trim();
  if (!code) return;
  const pre = block.parentElement;
  if (!pre || pre.tagName !== "PRE") return;
  try {
    const { default: mermaid } = await import("mermaid");
    mermaid.initialize({
      startOnLoad: false,
      theme:
        document.documentElement.getAttribute("data-theme") === "dark"
          ? "dark"
          : "default",
      securityLevel: "strict",
    });
    const id = `mmd-chat-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    const wrapper = document.createElement("div");
    wrapper.className = "stx-shell-ai-mermaid-diagram";
    const { svg } = await mermaid.render(id, code);
    appendSvgImage(wrapper, svg, "Mermaid diagram");
    pre.replaceWith(wrapper);
  } catch (err) {
    console.error("[MermaidRender]", err);
  }
}

/** Render a graphviz/dot code block as an SVG diagram inline */
async function renderGraphvizBlock(block: HTMLElement): Promise<void> {
  const code = block.textContent?.trim();
  if (!code) return;
  const pre = block.parentElement;
  if (!pre || pre.tagName !== "PRE") return;
  try {
    const { Graphviz } = await import("@hpcc-js/wasm-graphviz");
    const graphviz = await Graphviz.load();
    const svg = graphviz.dot(code);
    const wrapper = document.createElement("div");
    wrapper.className = "stx-shell-ai-mermaid-diagram";
    appendSvgImage(wrapper, svg, "Graphviz diagram");
    pre.replaceWith(wrapper);
  } catch (err) {
    console.error("[GraphvizRender]", err);
  }
}

/** A web URL or a same-site app path in plain text (an answer quoting a tool result). */
const LINKABLE = /(https?:\/\/[^\s<>"'）」』、。]+|\/apps\/[^\s<>"'）」』、。]+)/g;

/**
 * Turn URLs and `/apps/...` paths written as plain text (or as inline code)
 * into links, so a result a tool returned (a PDF, a run page) can be opened
 * from the answer. Text already inside a link is left alone.
 */
/**
 * What a bare link shows: a file by its name ("manuscript.pdf"), a page by
 * its address. The full address stays in the link and its title.
 */
function lastSegment(href: string): string {
  return href.split(/[?#]/)[0].split("/").filter(Boolean).pop() ?? "";
}

/** A link to a file (it ends in an extension: .pdf, .csv, ...). */
export function isFileLink(href: string): boolean {
  return /\.[A-Za-z0-9]{2,5}$/.test(lastSegment(href));
}

/** True inside the agent panel's iframe (/chat/?embed=1). */
export function inEmbeddedFrame(win: Window = window): boolean {
  try {
    return win.self !== win.top;
  } catch {
    return true; // a cross-origin parent: still a frame
  }
}

/**
 * Where a same-site link opens. Inside the panel's frame a page link moves
 * the page beside the panel (``_top``) and a file opens in a new tab; a link
 * that opened inside the frame left the page where it was (rehearsal 5).
 */
export function sameSiteTarget(href: string, embedded: boolean): string {
  if (isFileLink(href)) return "_blank";
  return embedded ? "_top" : "";
}

export function linkLabel(href: string): string {
  const last = lastSegment(href);
  if (isFileLink(href)) {
    try {
      return decodeURIComponent(last);
    } catch {
      return last;
    }
  }
  return href;
}

export function linkifyText(container: HTMLElement): number {
  const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const text = n as Text;
    if (!text.parentElement?.closest("a, pre") && LINKABLE.test(text.data)) {
      nodes.push(text);
    }
    LINKABLE.lastIndex = 0;
  }
  let made = 0;
  for (const text of nodes) {
    const parts = text.data.split(LINKABLE);
    const fragment = document.createDocumentFragment();
    parts.forEach((part, i) => {
      if (i % 2 === 0) {
        if (part) fragment.append(part);
        return;
      }
      const trailing = part.match(/[.,;:!?)\]]+$/)?.[0] ?? "";
      const href = trailing ? part.slice(0, -trailing.length) : part;
      const a = document.createElement("a");
      a.href = href;
      a.textContent = linkLabel(href);
      a.title = href;
      a.className = "stx-shell-ai-autolink";
      fragment.append(a);
      if (trailing) fragment.append(trailing);
      made += 1;
    });
    text.replaceWith(fragment);
  }
  return made;
}

/**
 * Links the model wrote that no step returned, on another host: an app path
 * keeps its path on this site (the host was made up), anything else becomes
 * plain text. ``returned`` holds the addresses the steps' results carried.
 */
export function guardLinks(container: HTMLElement, returned: Set<string>): number {
  let changed = 0;
  container.querySelectorAll<HTMLAnchorElement>("a[href]").forEach((a) => {
    const href = a.getAttribute("href") ?? "";
    if (a.hostname === window.location.hostname || returned.has(href)) return;
    changed += 1;
    if (a.pathname.startsWith("/apps/")) {
      a.setAttribute("href", `${a.pathname}${a.search}${a.hash}`);
      a.removeAttribute("target");
      return;
    }
    a.replaceWith(document.createTextNode(a.textContent ?? ""));
  });
  return changed;
}

/** Link plain URLs/app paths, then make external links open in a new tab. */
export function fixExternalLinks(container: HTMLElement): void {
  linkifyText(container);
  const embedded = inEmbeddedFrame();
  container.querySelectorAll<HTMLAnchorElement>("a[href]").forEach((a) => {
    if (a.hostname !== window.location.hostname) {
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      return;
    }
    const target = sameSiteTarget(a.getAttribute("href") ?? "", embedded);
    if (target) {
      a.target = target;
      a.rel = "noopener";
    }
  });
}

function escapeHtml(text: string): string {
  const el = document.createElement("span");
  el.textContent = text;
  return el.innerHTML;
}
