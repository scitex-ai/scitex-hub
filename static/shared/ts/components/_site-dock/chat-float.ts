/**
 * Agent panel — URL and theme helpers for the embedded chat (DOM wiring in
 * chat-panel.ts; where the panel sits is in agent-panel-state.ts).
 */

export const CHAT_URL = "/chat/";
export const EMBED_NAVIGATION_MESSAGE = "stx-embed-navigate";
/** postMessage type the embedded chat sends when the user sends a message. */
export const EMBED_SENT_MESSAGE = "stx-embed-sent";

/** postMessage type the parent sends to put the cursor in the composer. */
export const EMBED_FOCUS_MESSAGE = "stx-embed-focus";
/** postMessage type the embedded chat sends to collapse the panel (Alt+A again). */
export const EMBED_COLLAPSE_MESSAGE = "stx-embed-collapse";

export type EmbedTheme = "light" | "dark";

/** postMessage type the parent sends when its theme changes (theme-switcher.ts listens). */
export const EMBED_THEME_MESSAGE = "stx-embed-theme";

/** Validate an iframe navigation request and return a same-origin path. */
export function parentNavigationUrl(
  href: unknown,
  origin: string,
): string | null {
  if (typeof href !== "string") return null;
  try {
    const target = new URL(href, origin);
    if (target.origin !== origin) return null;
    if (target.protocol !== "http:" && target.protocol !== "https:")
      return null;
    return `${target.pathname}${target.search}${target.hash}`;
  } catch {
    return null;
  }
}

/** The page's effective theme: its data-theme, else the OS preference. */
export function effectiveTheme(
  dataTheme: string | null,
  prefersDark: boolean,
): EmbedTheme {
  if (dataTheme === "light" || dataTheme === "dark") return dataTheme;
  return prefersDark ? "dark" : "light";
}

export function embedUrl(
  path: string,
  title: string,
  theme?: EmbedTheme,
  project?: string,
): string {
  const qs = new URLSearchParams({
    embed: "1",
    ctx_path: path.slice(0, 200),
    ctx_title: title.slice(0, 120),
  });
  if (theme) qs.set("theme", theme);
  if (project !== undefined) qs.set("project", project);
  return `${CHAT_URL}?${qs.toString()}`;
}

/**
 * The page's project as "owner/project". A link may name it shorter (its slug
 * or its number); the page's own project then gives the full name, so the
 * panel's conversation is the same one on every page of the project.
 */
export function fullProjectName(
  named: string | null,
  page: { activeProjectKey?: string; activeProjectId?: string },
): string | undefined {
  const key = page.activeProjectKey;
  if (!named) return key;
  const same = named === page.activeProjectId || key?.endsWith(`/${named}`);
  return key && same ? key : named;
}
