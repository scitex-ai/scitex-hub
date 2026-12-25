/**
 * Monaco Editor Loader (Workspace Viewer)
 *
 * Loads the shared monaco-init module ON DEMAND, the first time the viewer
 * opens a text file.
 *
 * Why dynamic: this module is reached from `shared/workspace-viewer-init`,
 * which global_body_scripts.html includes on EVERY full-shell page. A static
 * `import { monaco } from "@/_lib/monaco-init"` here pulled the 3 MB
 * `_MonacoLoader` chunk (plus ~144 KB of editor CSS) into the signup, login
 * and settings pages, none of which show an editor (UX audit 2026-12-04, M7:
 * Lighthouse perf 39-63, ~5.5 MB per logged-in page). The viewer already
 * renders a plain <pre> fallback while Monaco is unavailable, so loading it
 * lazily changes nothing visible.
 *
 * Monaco is still bundled locally (no CDN); it just lives in its own chunk.
 */

let pending: Promise<boolean> | null = null;

/** Load Monaco editor, returning true if available. */
export function loadMonaco(): Promise<boolean> {
  if (!pending) {
    pending = import("@/_lib/monaco-init")
      .then(({ monaco }) => {
        if (monaco) return true;
        console.error("[MonacoLoader] Monaco not available after import");
        return false;
      })
      .catch((error) => {
        console.error("[MonacoLoader] failed to load Monaco", error);
        pending = null; // allow a retry on the next file open
        return false;
      });
  }
  return pending;
}
