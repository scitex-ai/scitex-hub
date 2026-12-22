/** Agent panel: the body says the conversation is loading, never shows a blank box. */

import { beforeEach, describe, expect, it, vi } from "vitest";

import { initChatPanel } from "@/components/_site-dock/chat-panel";

function mountPanel() {
  document.body.innerHTML = `
    <nav data-site-dock>
      <a href="/chat/" data-dock-chat-toggle aria-expanded="false">Chat</a>
    </nav>
    <button data-dock-chat-launcher hidden>Ask</button>
    <section data-dock-chat-panel hidden>
      <header data-dock-chat-head>
        <span data-dock-chat-title data-fallback="Chat">Chat</span>
        <button data-dock-chat-minimize>Minimize</button>
        <button data-dock-chat-close>Close</button>
      </header>
      <p data-dock-chat-loading hidden>Loading the assistant…</p>
      <iframe data-dock-chat-frame></iframe>
    </section>`;
  const one = <T extends HTMLElement>(selector: string) =>
    document.querySelector<T>(selector)!;
  return {
    dock: one("[data-site-dock]"),
    launcher: one<HTMLButtonElement>("[data-dock-chat-launcher]"),
    loading: one("[data-dock-chat-loading]"),
    frame: one<HTMLIFrameElement>("[data-dock-chat-frame]"),
    close: one<HTMLButtonElement>("[data-dock-chat-close]"),
  };
}

beforeEach(() => {
  localStorage.clear();
  document.documentElement.className = "";
  document.documentElement.removeAttribute("style");
  Object.defineProperty(window, "innerWidth", { value: 1280, configurable: true });
  Object.defineProperty(window, "innerHeight", { value: 780, configurable: true });
  window.history.replaceState(null, "", "/apps/writer/");
  vi.stubGlobal(
    "matchMedia",
    vi.fn(() => ({ matches: false, addEventListener: vi.fn() })),
  );
});

describe("agent panel loading state", () => {
  it("shows the loading line as soon as the panel opens a conversation", () => {
    // Arrange
    const ui = mountPanel();
    initChatPanel(ui.dock, { navigate: vi.fn() });
    // Act
    ui.launcher.click();
    // Assert
    expect(ui.loading.hidden).toBe(false);
  });

  it("hides the loading line once the conversation document has loaded", () => {
    // Arrange
    const ui = mountPanel();
    initChatPanel(ui.dock, { navigate: vi.fn() });
    ui.launcher.click();
    // Act
    ui.frame.dispatchEvent(new Event("load"));
    // Assert
    expect(ui.loading.hidden).toBe(true);
  });

  it("hides the loading line when the panel is closed before the load", () => {
    // Arrange
    const ui = mountPanel();
    initChatPanel(ui.dock, { navigate: vi.fn() });
    ui.launcher.click();
    // Act
    ui.close.click();
    // Assert
    expect(ui.loading.hidden).toBe(true);
  });
});

describe("a project switched without a page load", () => {
  const switchTo = (slug: string, projectId: number) =>
    window.dispatchEvent(
      new CustomEvent("scitex:project-switched", {
        detail: { ownerUsername: "lab", projectSlug: slug, projectId },
      }),
    );
  const project = (frame: HTMLIFrameElement) =>
    new URL(frame.src, "http://hub.test").searchParams.get("project");

  /** The panel, open on project "genes" with its conversation loaded. */
  function openPanel(search = "") {
    window.history.replaceState(null, "", `/apps/writer/${search}`);
    const ui = mountPanel();
    document.body.dataset.activeProjectKey = "lab/genes";
    document.body.dataset.activeProjectId = "17";
    initChatPanel(ui.dock, { navigate: vi.fn() });
    ui.launcher.click();
    ui.frame.dispatchEvent(new Event("load"));
    return ui;
  }

  it("moves the open panel to the new project", () => {
    const ui = openPanel();
    switchTo("cells", 18);
    expect(project(ui.frame)).toBe("lab/cells");
  });

  it("takes no input for the old project while the new one loads", () => {
    const ui = openPanel();
    switchTo("cells", 18);
    const during = ui.frame.inert;
    ui.frame.dispatchEvent(new Event("load"));
    expect([during, ui.frame.inert]).toEqual([true, false]);
  });

  it("does not reload the conversation when the project stays the same", () => {
    const ui = openPanel();
    const before = ui.frame.src;
    switchTo("genes", 17);
    expect([ui.frame.src, ui.frame.inert]).toEqual([before, false]);
  });

  it("keeps the project the page's address names", () => {
    const ui = openPanel("?project=lab%2Fgenes");
    switchTo("cells", 18);
    expect(project(ui.frame)).toBe("lab/genes");
  });
});
