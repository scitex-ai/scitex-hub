/** Agent panel lifecycle: open, collapse, close, remembered state, parent navigation. */

import { beforeEach, describe, expect, it, vi } from "vitest";

import { PANEL_STATE_KEY } from "@/components/_site-dock/agent-panel-state";
import { initChatPanel } from "@/components/_site-dock/chat-panel";
import { EMBED_PARENT_NAVIGATION } from "@/components/_site-dock/embed-navigation";

const SETTINGS = "/accounts/settings/ai-providers/";

function setViewport(width: number, height: number): void {
  Object.defineProperty(window, "innerWidth", { value: width, configurable: true });
  Object.defineProperty(window, "innerHeight", { value: height, configurable: true });
}

function mountPanel() {
  document.body.innerHTML = `
    <nav data-site-dock>
      <a href="/chat/" data-dock-chat-toggle aria-expanded="false">Chat</a>
    </nav>
    <button data-dock-chat-launcher hidden>Ask</button>
    <section data-dock-chat-panel hidden>
      <div data-dock-chat-resize tabindex="0"></div>
      <header data-dock-chat-head>
        <span data-dock-chat-title data-fallback="Chat">Chat</span>
        <button data-dock-chat-maximize data-label-max="Maximize" data-label-restore="Restore">Maximize</button>
        <button data-dock-chat-minimize>Minimize</button>
        <button data-dock-chat-close>Close</button>
      </header>
      <iframe data-dock-chat-frame></iframe>
    </section>`;
  const one = <T extends HTMLElement>(selector: string) =>
    document.querySelector<T>(selector)!;
  return {
    dock: one("[data-site-dock]"),
    toggle: one("[data-dock-chat-toggle]"),
    launcher: one<HTMLButtonElement>("[data-dock-chat-launcher]"),
    panel: one("[data-dock-chat-panel]"),
    title: one("[data-dock-chat-title]"),
    resizer: one("[data-dock-chat-resize]"),
    frame: one<HTMLIFrameElement>("[data-dock-chat-frame]"),
    minimize: one<HTMLButtonElement>("[data-dock-chat-minimize]"),
    close: one<HTMLButtonElement>("[data-dock-chat-close]"),
    maximize: one<HTMLButtonElement>("[data-dock-chat-maximize]"),
  };
}

function saved(): Record<string, unknown> {
  return JSON.parse(localStorage.getItem(PANEL_STATE_KEY) ?? "{}");
}

function trustedNavigation(frame: HTMLIFrameElement): MessageEvent {
  return new MessageEvent("message", {
    origin: window.location.origin,
    source: frame.contentWindow,
    data: { type: EMBED_PARENT_NAVIGATION, href: SETTINGS },
  });
}

const root = document.documentElement;

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  root.className = "";
  root.removeAttribute("style");
  setViewport(1280, 720);
  window.history.replaceState(null, "", "/");
  document.title = "";
  vi.stubGlobal(
    "matchMedia",
    vi.fn(() => ({ matches: false, addEventListener: vi.fn() })),
  );
});

describe("agent panel on a wide screen", () => {
  it("opens beside the page and gives the page its remaining width", () => {
    // Arrange
    const ui = mountPanel();
    initChatPanel(ui.dock, { navigate: vi.fn() });
    // Act
    ui.toggle.click();
    // Assert
    expect([
      ui.panel.hidden,
      ui.panel.dataset.mode,
      root.classList.contains("stx-agent-side"),
      root.style.getPropertyValue("--stx-agent-panel-width"),
      ui.launcher.hidden,
    ]).toEqual([false, "side", true, "380px", true]);
  });

  it("collapses to the launcher, releases the page width and keeps the conversation", () => {
    // Arrange
    const ui = mountPanel();
    initChatPanel(ui.dock, { navigate: vi.fn() });
    ui.toggle.click();
    const src = ui.frame.getAttribute("src");
    // Act
    ui.minimize.click();
    // Assert
    expect([
      ui.panel.hidden,
      ui.launcher.hidden,
      root.classList.contains("stx-agent-side"),
      root.style.getPropertyValue("--stx-agent-panel-width"),
      ui.frame.getAttribute("src"),
    ]).toEqual([true, false, false, "", src]);
  });

  it("one press on the launcher restores the same conversation frame", () => {
    // Arrange
    const ui = mountPanel();
    initChatPanel(ui.dock, { navigate: vi.fn() });
    ui.toggle.click();
    const src = ui.frame.getAttribute("src");
    ui.minimize.click();
    const assigned = vi.spyOn(ui.frame, "src", "set");
    // Act
    ui.launcher.click();
    // Assert
    expect([ui.panel.hidden, ui.frame.getAttribute("src"), assigned.mock.calls.length])
      .toEqual([false, src, 0]);
  });

  it("names the project in its header, not the page open beside it", () => {
    // Arrange
    document.title = "SERI Demo App · SciTeX";
    window.history.replaceState(null, "", "/apps/seri/?project=owner/first-study");
    const ui = mountPanel();
    initChatPanel(ui.dock, { navigate: vi.fn() });
    // Act
    ui.toggle.click();
    // Assert
    expect(ui.title.textContent).toBe("first-study");
  });

  it("remembers open and width for the next page and the next visit", () => {
    // Arrange
    const first = mountPanel();
    initChatPanel(first.dock, { navigate: vi.fn() });
    first.toggle.click();
    first.resizer.dispatchEvent(
      new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }),
    );
    // Act: a new page load reads the same browser storage
    const next = mountPanel();
    initChatPanel(next.dock, { navigate: vi.fn() });
    // Assert
    expect([
      saved(),
      next.panel.hidden,
      root.style.getPropertyValue("--stx-agent-panel-width"),
      new URL(next.frame.src).pathname,
    ]).toEqual([{ open: true, width: 404, sheet: "peek" }, false, "404px", "/chat/"]);
  });

  it("a remembered collapse stays collapsed and loads no frame", () => {
    // Arrange
    localStorage.setItem(
      PANEL_STATE_KEY,
      JSON.stringify({ open: false, width: 500, sheet: "peek" }),
    );
    const ui = mountPanel();
    // Act
    initChatPanel(ui.dock, { navigate: vi.fn() });
    // Assert
    expect([ui.panel.hidden, ui.launcher.hidden, ui.frame.hasAttribute("src")])
      .toEqual([true, false, false]);
  });

  it("sits on the left unless its markup says otherwise, and tells the page", () => {
    // Arrange
    const ui = mountPanel();
    // Act
    initChatPanel(ui.dock, { navigate: vi.fn() });
    // Assert
    expect([
      ui.panel.dataset.side,
      ui.launcher.dataset.side,
      root.getAttribute("data-agent-side"),
    ]).toEqual(["left", "left", "left"]);
  });

  it("a right-side panel still shrinks when ArrowRight moves its edge outward", () => {
    // Arrange
    const ui = mountPanel();
    ui.panel.dataset.side = "right";
    initChatPanel(ui.dock, { navigate: vi.fn() });
    ui.toggle.click();
    // Act
    ui.resizer.dispatchEvent(
      new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }),
    );
    // Assert
    expect(root.style.getPropertyValue("--stx-agent-panel-width")).toBe("356px");
  });

  it("dragging the left panel's edge to the right widens it to the pointer", () => {
    // Arrange
    const ui = mountPanel();
    initChatPanel(ui.dock, { navigate: vi.fn() });
    ui.toggle.click();
    const pointer = (type: string, clientX: number) =>
      new MouseEvent(type, { clientX, button: 0, bubbles: true }) as PointerEvent;
    const down = Object.assign(pointer("pointerdown", 380), {
      pointerId: 1,
      pointerType: "mouse",
    });
    const move = Object.assign(pointer("pointermove", 500), { pointerId: 1 });
    // Act
    ui.resizer.dispatchEvent(down);
    ui.resizer.dispatchEvent(move);
    // Assert
    expect(root.style.getPropertyValue("--stx-agent-panel-width")).toBe("500px");
  });

  it("the edge cannot be dragged past the page's minimum width", () => {
    // Arrange
    const ui = mountPanel();
    initChatPanel(ui.dock, { navigate: vi.fn() });
    ui.toggle.click();
    // Act
    for (let i = 0; i < 40; i += 1) {
      ui.resizer.dispatchEvent(
        new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }),
      );
    }
    // Assert
    expect(root.style.getPropertyValue("--stx-agent-panel-width")).toBe("720px");
  });
});

describe("agent panel on a phone", () => {
  beforeEach(() => setViewport(390, 844));

  it("opens as a bottom sheet at peek and does not narrow the page", () => {
    // Arrange
    const ui = mountPanel();
    initChatPanel(ui.dock, { navigate: vi.fn() });
    // Act
    ui.toggle.click();
    // Assert
    expect([
      ui.panel.dataset.mode,
      ui.panel.dataset.sheet,
      root.classList.contains("stx-agent-sheet"),
      root.classList.contains("stx-agent-side"),
      root.style.getPropertyValue("--stx-agent-sheet-height"),
    ]).toEqual(["sheet", "peek", true, false, "253px"]);
  });

  it("switches between peek and tall and remembers the height", () => {
    // Arrange
    const ui = mountPanel();
    initChatPanel(ui.dock, { navigate: vi.fn() });
    ui.toggle.click();
    // Act
    ui.maximize.click();
    const tall = [
      root.style.getPropertyValue("--stx-agent-sheet-height"),
      root.classList.contains("stx-agent-sheet-tall"),
      ui.maximize.getAttribute("aria-label"),
      saved().sheet,
    ];
    ui.maximize.click();
    // Assert
    expect([tall, root.style.getPropertyValue("--stx-agent-sheet-height"), saved().sheet])
      .toEqual([["726px", true, "Restore", "tall"], "253px", "peek"]);
  });

  it("is dismissed by its minimize button and returns from the launcher", () => {
    // Arrange
    const ui = mountPanel();
    initChatPanel(ui.dock, { navigate: vi.fn() });
    ui.toggle.click();
    // Act
    ui.minimize.click();
    const dismissed = [ui.panel.hidden, root.classList.contains("stx-agent-sheet")];
    ui.launcher.click();
    // Assert
    expect([dismissed, ui.panel.hidden]).toEqual([[true, false], false]);
  });
});

describe("agent panel frame and parent navigation", () => {
  it("loads canonical embedded Chat lazily with the current page, theme and project", () => {
    // Arrange
    window.history.replaceState(null, "", "/apps/writer/?project=example");
    document.title = "Current manuscript";
    document.documentElement.dataset.theme = "dark";
    const ui = mountPanel();
    initChatPanel(ui.dock, { navigate: vi.fn() });
    const before = ui.frame.getAttribute("src");
    // Act
    ui.toggle.click();
    const loaded = new URL(ui.frame.src);
    // Assert
    expect([before, loaded.pathname, Object.fromEntries(loaded.searchParams)]).toEqual([
      null, "/chat/", { embed: "1", ctx_path: "/apps/writer/",
        ctx_title: "Current manuscript", theme: "dark", project: "example" },
    ]);
  });

  it.each(["minimize", "escape"])("%s then reopen replaces a frame that left Chat", (action) => {
    // Arrange
    const ui = mountPanel();
    initChatPanel(ui.dock, { navigate: vi.fn() });
    ui.toggle.click();
    ui.frame.src = SETTINGS;
    // Act
    if (action === "minimize") {
      ui.minimize.click();
    } else {
      ui.panel.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    }
    const closed = ui.panel.hidden;
    ui.toggle.click();
    // Assert
    expect([closed, ui.panel.hidden, new URL(ui.frame.src).pathname]).toEqual([
      true, false, "/chat/",
    ]);
  });

  it("reloads the frame for the page now under the panel", () => {
    // Arrange
    window.history.replaceState(null, "", "/apps/writer/");
    const ui = mountPanel();
    initChatPanel(ui.dock, { navigate: vi.fn() });
    ui.toggle.click();
    ui.minimize.click();
    // Act
    window.history.replaceState(null, "", "/apps/live-paper/");
    ui.launcher.click();
    // Assert
    expect(new URL(ui.frame.src).searchParams.get("ctx_path")).toBe("/apps/live-paper/");
  });

  it("rejects untrusted frame navigation while keeping Chat open", () => {
    // Arrange
    const ui = mountPanel();
    const navigate = vi.fn();
    initChatPanel(ui.dock, { navigate });
    ui.toggle.click();
    // Act
    for (const message of [
      { origin: "https://other.example", source: ui.frame.contentWindow, href: SETTINGS },
      { origin: window.location.origin, source: window, href: SETTINGS },
      { origin: window.location.origin, source: ui.frame.contentWindow, href: "/unrelated/" },
    ]) window.dispatchEvent(new MessageEvent("message", {
      origin: message.origin, source: message.source,
      data: { type: EMBED_PARENT_NAVIGATION, href: message.href },
    }));
    // Assert
    expect([navigate.mock.calls.length, ui.panel.hidden, new URL(ui.frame.src).pathname])
      .toEqual([0, false, "/chat/"]);
  });

  it("closes and resets before navigating, and coalesces repeated clicks", () => {
    const ui = mountPanel();
    const navigate = vi.fn();
    initChatPanel(ui.dock, { navigate });
    ui.toggle.click();
    expect(ui.panel.hidden).toBe(false);
    expect(ui.frame.getAttribute("src")).toContain("/chat/?embed=1");

    const event = trustedNavigation(ui.frame);
    window.dispatchEvent(event);
    window.dispatchEvent(event);

    expect(navigate).toHaveBeenCalledTimes(1);
    expect(navigate).toHaveBeenCalledWith(SETTINGS);
    expect(ui.panel.hidden).toBe(true);
    expect(ui.toggle.getAttribute("aria-expanded")).toBe("false");
    expect(root.classList.contains("stx-agent-side")).toBe(false);
    expect(ui.frame.hasAttribute("src")).toBe(false);
    expect(saved().open).toBe(false);
  });

  it("Back or Cancel restores a fresh panel that can navigate again", () => {
    const ui = mountPanel();
    const navigate = vi.fn();
    initChatPanel(ui.dock, { navigate });
    ui.toggle.click();
    window.dispatchEvent(trustedNavigation(ui.frame));

    window.dispatchEvent(new Event("pageshow"));
    ui.toggle.click();
    expect(ui.panel.hidden).toBe(false);
    expect(ui.frame.getAttribute("src")).toContain("/chat/?embed=1");
    window.dispatchEvent(trustedNavigation(ui.frame));

    expect(navigate).toHaveBeenCalledTimes(2);
  });

  it("Close discards the frame and reopen starts canonical Chat", () => {
    const ui = mountPanel();
    initChatPanel(ui.dock, { navigate: vi.fn() });
    ui.toggle.click();

    ui.close.click();
    expect(ui.panel.hidden).toBe(true);
    expect(ui.frame.hasAttribute("src")).toBe(false);

    ui.toggle.click();
    expect(ui.panel.hidden).toBe(false);
    expect(ui.frame.getAttribute("src")).toContain("/chat/?embed=1");
  });

  it("keeps the panel open when the assistant opens an app page", () => {
    // Arrange
    const ui = mountPanel();
    const navigate = vi.fn();
    initChatPanel(ui.dock, { navigate });
    ui.toggle.click();
    // Act
    window.dispatchEvent(new MessageEvent("message", {
      origin: window.location.origin,
      source: ui.frame.contentWindow,
      data: { type: EMBED_PARENT_NAVIGATION, href: "/apps/live-paper/?project=u%2Fp" },
    }));
    // Assert
    expect([navigate.mock.calls, ui.panel.hidden, saved().open]).toEqual([
      [["/apps/live-paper/?project=u%2Fp"]],
      false,
      true,
    ]);
  });
});
