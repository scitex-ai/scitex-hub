/**
 * The viewer shows the file the reader opened last, whatever order the
 * loads finish in.
 *
 * Seen in the iPhone file-tree browser test (2026-12-14): the page restored
 * README.md while the reader tapped notes/results.md. Both loads were in
 * flight; README's response came back last and was drawn under the
 * results.md tab, so the tapped file never appeared.
 *
 * No mocking library: the fetch is a plain function whose real Responses
 * are released in a chosen order.
 */

import { describe, it, expect, beforeEach } from "vitest";

import { WorkspaceViewer } from "@/components/workspace-viewer";

type Pending = { url: string; release: () => void };

function heldFetch(bodies: Record<string, string>) {
  const pending: Pending[] = [];
  const fetchImpl = (url: string): Promise<Response> =>
    new Promise((resolve) => {
      const path = Object.keys(bodies).find((p) => url.includes(p));
      if (!path) throw new Error(`unexpected url ${url}`);
      pending.push({
        url,
        release: () => resolve(new Response(bodies[path], { status: 200 })),
      });
    });
  /** Answer every load of ``path`` still in flight (an open may fetch twice). */
  const release = (path: string) => {
    const due = pending.filter((p) => p.url.includes(path));
    if (!due.length) throw new Error(`no load in flight for ${path}`);
    due.forEach((p) => {
      p.release();
      pending.splice(pending.indexOf(p), 1);
    });
  };
  return { fetchImpl, release };
}

function makeViewer(fetchImpl: (url: string) => Promise<Response>) {
  const el = () => document.body.appendChild(document.createElement("div"));
  const previewContainer = el();
  const viewer = new WorkspaceViewer({
    tabsContainer: el(),
    monacoContainer: el(),
    mediaContainer: el(),
    previewContainer,
    storageKey: "latest-open-wins-tabs",
    fetchImpl,
  });
  return { viewer, previewContainer };
}

const BODIES = {
  "README.md": "# Shared demo\n",
  "notes/results.md": "# Results\n\nAccuracy 0.93 on the held-out set.\n",
};

describe("workspace viewer: overlapping opens", () => {
  beforeEach(() => {
    document.body.replaceChildren();
    localStorage.clear();
  });

  it("shows the later-opened file when the earlier load finishes last", async () => {
    // Arrange
    const { fetchImpl, release } = heldFetch(BODIES);
    const { viewer, previewContainer } = makeViewer(fetchImpl);
    const restored = viewer.openFile("README.md");
    const tapped = viewer.openFile("notes/results.md");
    // Act: the tapped file arrives first, the restored one after it
    release("notes/results.md");
    await tapped;
    release("README.md");
    await restored;
    // Assert
    expect(previewContainer.textContent).toContain("Accuracy 0.93");
  });

  it("does not draw the superseded file at all", async () => {
    // Arrange
    const { fetchImpl, release } = heldFetch(BODIES);
    const { viewer, previewContainer } = makeViewer(fetchImpl);
    const restored = viewer.openFile("README.md");
    const tapped = viewer.openFile("notes/results.md");
    // Act
    release("notes/results.md");
    await tapped;
    release("README.md");
    await restored;
    // Assert
    expect(previewContainer.textContent).not.toContain("Shared demo");
  });

  it("still shows a single open file", async () => {
    // Arrange
    const { fetchImpl, release } = heldFetch(BODIES);
    const { viewer, previewContainer } = makeViewer(fetchImpl);
    const opened = viewer.openFile("notes/results.md");
    // Act
    release("notes/results.md");
    await opened;
    // Assert
    expect(previewContainer.textContent).toContain("Accuracy 0.93");
  });
});
