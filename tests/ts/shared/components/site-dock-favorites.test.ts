/** The dock's favorites row mirrors pin / unpin without a reload. */
import { beforeEach, describe, expect, it } from "vitest";

import {
  DOCK_FAVORITES_CAPACITY,
  syncDockFavorite,
} from "@/components/_site-dock/favorites-menu";
import { isOwnedByDock } from "@/components/_site-dock/outside-press";

function setup(favorites: string[]): HTMLElement {
  const items = favorites
    .map((name) => `<a href="/apps/${name}/" data-dock-favorite="${name}"></a>`)
    .join("");
  document.body.innerHTML = `
    <nav data-site-dock class="site-dock${favorites.length ? " site-dock--two-rows" : ""}">
      <span data-dock-favorites ${favorites.length ? "" : "hidden"}>${items}</span>
      <span data-dock-apps></span>
    </nav>`;
  return document.querySelector<HTMLElement>("[data-site-dock]")!;
}

function button(name: string): HTMLElement {
  const a = document.createElement("a");
  a.href = `/apps/${name}/`;
  a.dataset.dockItem = name;
  return a;
}

function names(): string[] {
  return Array.from(
    document.querySelectorAll<HTMLElement>("[data-dock-favorite]"),
  ).map((el) => el.dataset.dockFavorite || "");
}

describe("dock favorites row", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  it("adds the first favorite and turns the dock into two rows", () => {
    // Arrange
    const dock = setup([]);
    // Act
    syncDockFavorite("seri", true, button("seri"));
    // Assert
    expect(dock.classList.contains("site-dock--two-rows")).toBe(true);
  });

  it("shows the favorites row once it holds an app", () => {
    // Arrange
    setup([]);
    // Act
    syncDockFavorite("seri", true, button("seri"));
    // Assert
    expect(document.querySelector<HTMLElement>("[data-dock-favorites]")!.hidden).toBe(false);
  });

  it("never adds a fifth favorite to the row", () => {
    // Arrange
    setup(["a", "b", "c", "d"]);
    // Act
    syncDockFavorite("e", true, button("e"));
    // Assert
    expect(names()).toHaveLength(DOCK_FAVORITES_CAPACITY);
  });

  it("does not add the same app twice", () => {
    // Arrange
    setup(["seri"]);
    // Act
    syncDockFavorite("seri", true, button("seri"));
    // Assert
    expect(names()).toEqual(["seri"]);
  });

  it("removing the last favorite returns to the one-row dock", () => {
    // Arrange
    const dock = setup(["seri"]);
    // Act
    syncDockFavorite("seri", false);
    // Assert
    expect(dock.classList.contains("site-dock--two-rows")).toBe(false);
  });

  it("treats a press on the favorites menu as a press on the dock", () => {
    // Arrange
    const dock = setup(["seri"]);
    const menu = document.createElement("div");
    menu.dataset.dockMenu = "";
    document.body.appendChild(menu);
    // Act
    const owned = isOwnedByDock(dock, menu);
    // Assert
    expect(owned).toBe(true);
  });
});
