/**
 * The dock's favorites row (operator 2026-12-12: "2 rows x 4 cols").
 *
 * Markup: templates/global_base_partials/site_dock.html ([data-dock-favorites])
 * Styles: static/shared/css/components/site-dock-favorites.css
 *
 * The row shows the user's first launcher favorites. Pinning happens where
 * apps live (Home: an app's menu or its Edit dialog); here a long-press on a
 * phone, or a right-click with a mouse, opens a one-item menu to unpin. No
 * visible button is added to the dock.
 *
 * Favorites are stored server-side by the launcher's display API, so the
 * row is the same on every device.
 */

import { getCsrfToken } from "@utils/csrf";
import { showToast } from "@utils/ui";

/** Matches launcher_dock.DOCK_FAVORITES_CAPACITY. */
export const DOCK_FAVORITES_CAPACITY = 4;
/** Hold this long (ms) on a favorite to open its menu. */
export const LONG_PRESS_MS = 500;
/** Finger travel (px) that reads as a scroll and cancels the long-press. */
const PRESS_SLOP_PX = 10;
const TWO_ROWS = "site-dock--two-rows";

function favoriteUrl(name: string): string {
  return `/apps/store/api/${encodeURIComponent(name)}/launcher-display/`;
}

/** POST the launcher's favorite flag; resolves true when the server saved it. */
export async function saveFavorite(
  name: string,
  favorite: boolean,
): Promise<boolean> {
  try {
    const response = await fetch(favoriteUrl(name), {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": getCsrfToken(),
      },
      body: JSON.stringify({ favorite }),
    });
    const data = (await response.json().catch(() => ({}))) as {
      success?: boolean;
    };
    return response.ok && data.success === true;
  } catch {
    return false;
  }
}

function favoritesRow(root: ParentNode = document): HTMLElement | null {
  return root.querySelector<HTMLElement>("[data-dock-favorites]");
}

/** Show the row (and the two-row dock) only while it holds a favorite. */
function syncRowVisibility(row: HTMLElement): void {
  const empty = !row.querySelector("[data-dock-favorite]");
  row.hidden = empty;
  row.closest("[data-site-dock]")?.classList.toggle(TWO_ROWS, !empty);
}

/**
 * Mirror a favorite change made elsewhere on the page (Home's app menu) into
 * the dock without a reload. ``button`` is the dock button to add.
 */
export function syncDockFavorite(
  name: string,
  favorite: boolean,
  button?: HTMLElement,
): void {
  const row = favoritesRow();
  if (!row) return;
  const existing = Array.from(
    row.querySelectorAll<HTMLElement>("[data-dock-favorite]"),
  ).filter((el) => el.dataset.dockFavorite === name);
  if (!favorite) {
    existing.forEach((el) => el.remove());
  } else if (
    !existing.length &&
    button &&
    row.querySelectorAll("[data-dock-favorite]").length <
      DOCK_FAVORITES_CAPACITY
  ) {
    button.removeAttribute("data-dock-item");
    button.dataset.dockFavorite = name;
    button.classList.remove("is-active");
    row.appendChild(button);
  }
  syncRowVisibility(row);
}

class FavoritesMenu {
  private menu: HTMLElement | null = null;
  private suppressClick = false;

  constructor(private row: HTMLElement) {}

  init(): void {
    this.row.addEventListener("contextmenu", (e) => {
      const item = this.itemAt(e.target);
      if (!item) return;
      e.preventDefault();
      this.open(item);
    });
    this.row.addEventListener("pointerdown", (e) => this.press(e));
    // A long-press must not ALSO follow the link when the finger lifts.
    this.row.addEventListener(
      "click",
      (e) => {
        if (!this.suppressClick) return;
        this.suppressClick = false;
        e.preventDefault();
        e.stopPropagation();
      },
      true,
    );
    document.addEventListener("pointerdown", (e) => {
      if (this.menu && !this.menu.contains(e.target as Node)) this.close();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") this.close();
    });
    window.addEventListener("scroll", () => this.close(), { passive: true });
  }

  private itemAt(target: EventTarget | null): HTMLElement | null {
    return target instanceof Element
      ? target.closest<HTMLElement>("[data-dock-favorite]")
      : null;
  }

  private press(down: PointerEvent): void {
    const item = this.itemAt(down.target);
    // A mouse has a real context menu; the timer is for touch and pen.
    if (!item || down.pointerType === "mouse") return;
    const timer = window.setTimeout(() => {
      done();
      this.suppressClick = true;
      this.open(item);
    }, LONG_PRESS_MS);
    const onMove = (e: PointerEvent) => {
      if (
        Math.hypot(e.clientX - down.clientX, e.clientY - down.clientY) >
        PRESS_SLOP_PX
      ) {
        done();
      }
    };
    const done = () => {
      window.clearTimeout(timer);
      document.removeEventListener("pointermove", onMove);
      document.removeEventListener("pointerup", done);
      document.removeEventListener("pointercancel", done);
    };
    document.addEventListener("pointermove", onMove);
    document.addEventListener("pointerup", done);
    document.addEventListener("pointercancel", done);
  }

  private open(item: HTMLElement): void {
    this.close();
    const name = item.dataset.dockFavorite || "";
    if (!name) return;
    const menu = document.createElement("div");
    menu.className = "site-dock-menu";
    // Owned by the dock: a press here must not collapse it (outside-press.ts).
    menu.dataset.dockMenu = "";
    menu.setAttribute("role", "menu");
    const remove = document.createElement("button");
    remove.type = "button";
    remove.setAttribute("role", "menuitem");
    const icon = document.createElement("i");
    icon.className = "fas fa-star";
    icon.setAttribute("aria-hidden", "true");
    remove.append(
      icon,
      document.createTextNode(
        this.row.dataset.labelRemove || "Remove from Favorites",
      ),
    );
    remove.addEventListener("click", () => void this.unpin(name));
    menu.appendChild(remove);
    document.body.appendChild(menu);
    this.menu = menu;
    this.place(item, menu);
    remove.focus();
  }

  /** Above the icon (the dock sits at the bottom), kept on screen. */
  private place(item: HTMLElement, menu: HTMLElement): void {
    const anchor = item.getBoundingClientRect();
    const box = menu.getBoundingClientRect();
    const margin = 8;
    let top = anchor.top - box.height - 6;
    if (top < margin) top = anchor.bottom + 6;
    const left = Math.max(
      margin,
      Math.min(
        anchor.left + anchor.width / 2 - box.width / 2,
        window.innerWidth - box.width - margin,
      ),
    );
    menu.style.top = `${top}px`;
    menu.style.left = `${left}px`;
  }

  private close(): void {
    this.menu?.remove();
    this.menu = null;
  }

  private async unpin(name: string): Promise<void> {
    this.close();
    if (!(await saveFavorite(name, false))) {
      showToast(
        this.row.dataset.labelFailed || "Could not update Favorites.",
        "error",
      );
      return;
    }
    syncDockFavorite(name, false);
    // Home's Favorites page shows the same list; keep it honest too.
    document.dispatchEvent(
      new CustomEvent("stx:favorite-changed", {
        detail: { name, favorite: false },
      }),
    );
    showToast(
      this.row.dataset.labelRemoved || "Removed from Favorites.",
      "success",
    );
  }
}

export function initFavoritesMenu(dock: HTMLElement): void {
  const row = favoritesRow(dock);
  if (row) new FavoritesMenu(row).init();
}
