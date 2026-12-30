/** The open dock collapses on a page press and never follows the user to the next page. */
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { SiteDock } from "@/components/site-dock";
import { MINIMIZED_CLASS, MINIMIZED_KEY } from "@/components/_site-dock/minimize";

function setup(): { dock: HTMLElement; action: HTMLElement; app: HTMLElement; chat: HTMLElement; panel: HTMLElement } {
  document.body.innerHTML = `
    <main><button id="plot">Plot</button></main>
    <nav data-site-dock>
      <button data-dock-grabber data-label-show="Show" data-label-move="Move"></button>
      <a id="app" href="#figrecipe">FigRecipe</a>
      <a id="chat" href="#chat" data-dock-chat-toggle>Chat</a>
    </nav>
    <section data-dock-chat-panel hidden><button id="in-panel">x</button></section>`;
  const dock = document.querySelector<HTMLElement>("[data-site-dock]")!;
  new SiteDock(dock).init();
  return {
    dock,
    action: document.querySelector<HTMLElement>("#plot")!,
    app: document.querySelector<HTMLElement>("#app")!,
    chat: document.querySelector<HTMLElement>("#chat")!,
    panel: document.querySelector<HTMLElement>("#in-panel")!,
  };
}

function press(target: HTMLElement): void {
  const event = new MouseEvent("pointerdown", { bubbles: true, cancelable: true, button: 0 });
  Object.defineProperty(event, "pointerId", { value: 1 });
  Object.defineProperty(event, "pointerType", { value: "touch" });
  target.dispatchEvent(event);
}

describe("site dock collapses when the user works on the page", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    localStorage.setItem(MINIMIZED_KEY, "0"); // the user opened the dock
  });
  afterEach(() => { document.body.innerHTML = ""; });

  it("collapses the open dock on a page press and saves the pill", () => {
    const { dock, action } = setup();
    press(action);
    expect({ minimized: dock.classList.contains(MINIMIZED_CLASS), saved: localStorage.getItem(MINIMIZED_KEY) })
      .toEqual({ minimized: true, saved: "1" });
  });

  it("does not swallow the page press", () => {
    const { action } = setup();
    let clicked = 0;
    action.addEventListener("pointerdown", () => { clicked += 1; });
    press(action);
    expect(clicked).toBe(1);
  });

  it("stays open for presses inside the dock and the chat panel", () => {
    const { dock, app, panel } = setup();
    press(app);
    press(panel);
    expect(dock.classList.contains(MINIMIZED_CLASS)).toBe(false);
  });

  it("stays open for a press on the chat's launcher, which would move away", () => {
    // Arrange
    const { dock } = setup();
    document.body.insertAdjacentHTML("beforeend", "<button data-dock-chat-launcher></button>");
    // Act
    press(document.querySelector<HTMLElement>("[data-dock-chat-launcher]")!);
    // Assert
    expect(dock.classList.contains(MINIMIZED_CLASS)).toBe(false);
  });

  it("opens the next page with the pill after following a dock app link", () => {
    const { app } = setup();
    app.click();
    expect(localStorage.getItem(MINIMIZED_KEY)).toBe("1");
  });

  it("keeps the dock open when the chat toggle is clicked", () => {
    const { chat } = setup();
    chat.addEventListener("click", (e) => e.preventDefault());
    chat.click();
    expect(localStorage.getItem(MINIMIZED_KEY)).toBe("0");
  });
});
