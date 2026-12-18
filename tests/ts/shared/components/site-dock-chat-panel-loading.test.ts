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
