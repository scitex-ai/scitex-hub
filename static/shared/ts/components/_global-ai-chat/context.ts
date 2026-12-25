/**
 * Reads the active project slug: explicit `?project=` first, then a project
 * selector of the page, then the project the page itself is about.
 *
 * `?project=` is the cross-app deep-link convention (Writer, Scholar,
 * Clew all accept it) — an explicit param beats the implicit header
 * selection so a link like /chat/?project=owner/slug scopes the agent
 * to that project even when another project is active in the header.
 *
 * The server always resolves paths using request.user — the client only
 * supplies the slug so the server can look up the right project for the
 * authenticated user (same permissions as the user themselves).
 */
export function readActiveProjectSlug(): string {
  // 0. Explicit ?project= deep-link wins (beta golden path step 6).
  try {
    const qp = new URLSearchParams(window.location.search).get("project");
    if (qp && qp.trim()) return qp.trim();
  } catch {
    /* non-browser context (tests): fall through to DOM */
  }

  // 1. After a JS-driven switch, the selected item gets the 'active' class
  const byActive = document.querySelector<HTMLElement>(
    ".dropdown-project-item.active[data-project-slug]",
  );
  if (byActive) return byActive.getAttribute("data-project-slug") ?? "";

  // 2. On initial page load, Django renders the check mark as visible
  const byCheck = Array.from(
    document.querySelectorAll<HTMLElement>(
      ".dropdown-project-item[data-project-slug]",
    ),
  ).find((el) => {
    const check = el.querySelector<HTMLElement>(".project-item-check");
    return check && check.style.display !== "none";
  });
  if (byCheck) return byCheck.getAttribute("data-project-slug") ?? "";

  // 3. The project the page is about (global_base.html), which the chat also
  //    names above the question: the header has had no selector since 2026-09.
  const ofThePage = document.body?.dataset.activeProjectKey?.trim();
  if (ofThePage) return ofThePage;

  // 4. Fall back to the first available project (single-project users)
  const first = document.querySelector<HTMLElement>(
    ".dropdown-project-item[data-project-slug]",
  );
  return first?.getAttribute("data-project-slug") ?? "";
}

/** Page hints the page marks with data-ai-hint, plus the open file. */
export function collectPageHints(): string[] {
  const hints: string[] = [];
  document.querySelectorAll<HTMLElement>("[data-ai-hint]").forEach((el) => {
    const hint = el.dataset.aiHint;
    if (hint) hints.push(hint);
  });

  // Include dynamic viewer state (currently open file)
  const viewerSidebar = document.getElementById("ws-viewer-sidebar");
  const activeFile = viewerSidebar?.dataset.aiViewerActive;
  if (activeFile) {
    hints.push(`Currently open in editor: ${activeFile}`);
  }

  return hints;
}
