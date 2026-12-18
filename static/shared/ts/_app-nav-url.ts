/**
 * URL for an in-app navigation state (app-navigation-history.ts).
 *
 * Pure so it can be tested without the history singleton.
 *
 * Module pages retain their address and query within the same app. A switch
 * to another app carries the explicit project selection. On a project page
 * (/<owner>/<slug>/...), opening a file points the URL at
 * that file's /blob/ deep link, so the address bar is a shareable link to what
 * is on screen. It used to be rewritten to /apps/<owner>/ — the owner segment
 * mistaken for a module name — which dropped the project and the path (site
 * audit 2026-09-14, D12).
 */

export interface NavUrlState {
  module: string;
  file?: string;
}

export interface NavUrlLocation {
  pathname: string;
  search: string;
  hash?: string;
}

/**
 * @param loc          current location
 * @param state        navigation state being pushed/replaced
 * @param projectBase  "/<owner>/<slug>/" of the project whose tree is on the
 *                     page, or null when the page shows no project tree
 */
export function buildNavUrl(
  loc: NavUrlLocation,
  state: NavUrlState,
  projectBase: string | null,
): string {
  const { pathname, search, hash = "" } = loc;
  const sourcePrefix = ["/apps/workspace/", "/apps/", "/workspace/"].find(
    (prefix) => pathname.startsWith(prefix),
  );
  if (sourcePrefix) {
    const routeSlugs: Record<string, string> = {
      my_projects: "my-projects",
      public_projects: "public-projects",
    };
    const targetPrefix = sourcePrefix === "/apps/workspace/" ? sourcePrefix : "/apps/";
    const targetSlug = routeSlugs[state.module] ?? state.module;
    const sourceSlug = pathname.slice(sourcePrefix.length).split("/", 1)[0];
    if (sourceSlug === targetSlug) return pathname + search + hash;

    const selection = new URLSearchParams();
    for (const project of new URLSearchParams(search).getAll("project")) {
      selection.append("project", project);
    }
    const query = selection.toString();
    return `${targetPrefix}${targetSlug}/${query ? `?${query}` : ""}`;
  }
  if (projectBase && pathname.startsWith(projectBase)) {
    if (!state.file) return pathname + search;
    const encoded = state.file
      .replace(/^\/+/, "")
      .split("/")
      .map(encodeURIComponent)
      .join("/");
    return `${projectBase}blob/${encoded}`;
  }
  // Any other page: leave its URL alone rather than invent a module URL.
  return pathname + search;
}
