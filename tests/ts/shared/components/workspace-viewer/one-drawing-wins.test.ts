/** A file is loaded once per opening; opened twice, the late drawing must not win. */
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

describe("one opening of a file", () => {
  it.each(["flow.mmd", "table.csv", "notes.txt", "notes.md"])("loads %s once", async (name) => {
    // Arrange
    const loaded: string[] = [];
    const answer = async (url: string) => {
      if (String(url).includes(name)) loaded.push(String(url));
      return new Response("a,b\n1,2\n", { status: 200 });
    };
    globalThis.fetch = answer as unknown as typeof fetch;
    localStorage.setItem("ws-viewer-mode", "preview");
    const viewer = new WorkspaceViewer({
      tabsContainer: box(),
      monacoContainer: box(),
      mediaContainer: box(),
      fetchImpl: answer,
    });
    // Act
    await viewer.openFile(name);
    await new Promise((r) => setTimeout(r, 50));
    // Assert
    expect(loaded).toHaveLength(1);
  });
});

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
    await Promise.all([viewer.openFile("flow.mmd"), viewer.openFile("flow.mmd")]);
    await vi.waitFor(() => expect(calls).toBe(2), 5_000);
    await new Promise((r) => setTimeout(r, 200));
    // Assert
    expect(media.textContent!.trim()).toBe("Empty diagram file");
  });
});
