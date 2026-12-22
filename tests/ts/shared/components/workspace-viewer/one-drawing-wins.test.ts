/** Opening a file draws it once for its tab and once for the call: the late one must not win. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { WorkspaceViewer } from "@/components/workspace-viewer/index";

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
  localStorage.clear();
});

function box(): HTMLElement {
  return document.body.appendChild(document.createElement("div"));
}

describe("two drawings of one file", () => {
  it("a slow drawing that fails does not replace the finished one", async () => {
    // Arrange: the first request fails, but only after the second was answered
    // (with an empty file, which the diagram viewer says).
    let calls = 0;
    globalThis.fetch = (async () => {
      if (++calls === 1) {
        await new Promise((r) => setTimeout(r, 80));
        return new Response("", { status: 500 });
      }
      return new Response("", { status: 200 });
    }) as typeof fetch;
    localStorage.setItem("ws-viewer-mode", "preview");
    const media = box();
    const viewer = new WorkspaceViewer({
      tabsContainer: box(),
      monacoContainer: box(),
      mediaContainer: media,
    });
    // Act
    await viewer.openFile("flow.mmd");
    await vi.waitFor(() => expect(calls).toBe(2), 5_000);
    await new Promise((r) => setTimeout(r, 200));
    // Assert
    expect(media.textContent!.trim()).toBe("Empty diagram file");
  });
});
