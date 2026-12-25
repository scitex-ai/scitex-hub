/**
 * Repository Monitor Feed Renderer
 * DOM component for displaying real-time file change entries.
 *
 * A change the AI made (actor "agent", announced by the Hub:
 * apps/infra/project_app/services/file_changes.py) carries a marker naming
 * what the AI did (「AI が作成」/「AI が更新」/「AI が削除」), flashes, and briefly lights the header so a collapsed "Recent"
 * panel still shows that the AI changed something (operator, 2026-12-21).
 */

import type { FsEvent } from "./types";

const MAX_ENTRIES = 500;
const DEBOUNCE_WINDOW_MS = 500;
const STATUS_BADGE_ID = "repo-monitor-status";
const HEADER_ID = "repo-monitor-header";
/** How long a new entry (and the header, for the AI's) stays lit. */
export const FLASH_MS = 6000;

type EventIconMap = Record<FsEvent["event"], string>;

const EVENT_ICONS: EventIconMap = {
  create: "fa-plus",
  modify: "fa-pen",
  delete: "fa-minus",
  move: "fa-arrow-right",
};

export class RepoMonitorFeed {
  private container: HTMLElement;
  private statusBadge: HTMLElement | null;
  // Track last modify time per path for debouncing
  private lastModifyTime: Map<string, number> = new Map();

  constructor(container: HTMLElement) {
    this.container = container;
    this.statusBadge = document.getElementById(STATUS_BADGE_ID);
    this.container.addEventListener("click", this.handleEntryClick.bind(this));
    this.container.addEventListener(
      "contextmenu",
      this.handleEntryContextMenu.bind(this),
    );
  }

  addEvent(event: FsEvent): void {
    const now = Date.now();
    if (event.actor === "agent") this.flashHeader();

    // Debounce rapid modify events for same path
    if (event.event === "modify") {
      const lastTime = this.lastModifyTime.get(event.path);
      if (lastTime && now - lastTime < DEBOUNCE_WINDOW_MS) {
        this.updateExistingEntry(event);
        this.lastModifyTime.set(event.path, now);
        return;
      }
      this.lastModifyTime.set(event.path, now);
    }

    const entry = this.buildEntry(event);
    const wasAtTop = this.container.scrollTop === 0;

    this.container.prepend(entry);
    this.trimEntries();

    if (wasAtTop) {
      this.container.scrollTop = 0;
    }

    this.updateStatusBadge();
  }

  private buildEntry(event: FsEvent): HTMLElement {
    const div = document.createElement("div");
    div.className = `repo-monitor-entry rm-${event.event}`;
    div.dataset.path = event.path;
    div.dataset.event = event.event;

    const timeSpan = document.createElement("span");
    timeSpan.className = "rm-time";
    timeSpan.textContent = this.formatTimestamp(event.timestamp);

    const iconSpan = document.createElement("span");
    iconSpan.className = "rm-icon";
    iconSpan.innerHTML = `<i class="fas ${EVENT_ICONS[event.event]}"></i>`;

    const pathSpan = document.createElement("span");
    pathSpan.className = "rm-path";
    pathSpan.title = event.path;
    pathSpan.textContent = event.path;

    div.appendChild(timeSpan);
    div.appendChild(iconSpan);
    div.appendChild(pathSpan);
    if (event.actor === "agent") this.markAgent(div, event.event);
    if (!event.initial) this.flash(div);

    return div;
  }

  /**
   * The AI marker, named for what the AI did: 「AI が作成」, 「AI が更新」,
   * 「AI が削除」 or 「AI が移動」 (translated text from the template). An
   * event without its own text falls back to 「AI が更新」.
   */
  private markAgent(div: HTMLElement, event: FsEvent["event"]): void {
    div.classList.add("rm-by-agent");
    if (div.querySelector(".rm-actor")) return;
    const msgs = document.getElementById("ws-repo-monitor")?.dataset ?? {};
    const own = `msgAgent${event[0].toUpperCase()}${event.slice(1)}`;
    const label = msgs[own] || msgs.msgAgentChanged || "Updated by AI";
    const actor = document.createElement("span");
    actor.className = "rm-actor";
    actor.textContent = label;
    div.appendChild(actor);
  }

  private flash(el: HTMLElement): void {
    el.classList.add("rm-flash");
    setTimeout(() => el.classList.remove("rm-flash"), FLASH_MS);
  }

  private flashHeader(): void {
    const header = document.getElementById(HEADER_ID);
    if (header) this.flash(header);
  }

  private updateExistingEntry(event: FsEvent): void {
    const existing = this.container.querySelector<HTMLElement>(
      `.repo-monitor-entry[data-path="${CSS.escape(event.path)}"]`,
    );
    if (!existing) {
      const entry = this.buildEntry(event);
      this.container.prepend(entry);
      this.trimEntries();
      this.updateStatusBadge();
      return;
    }

    // Update timestamp on existing entry
    const timeSpan = existing.querySelector<HTMLElement>(".rm-time");
    if (timeSpan) {
      timeSpan.textContent = this.formatTimestamp(event.timestamp);
    }
    if (event.actor === "agent") this.markAgent(existing, event.event);
    this.flash(existing);

    // Move to top
    this.container.prepend(existing);
  }

  private trimEntries(): void {
    const entries = this.container.querySelectorAll(".repo-monitor-entry");
    if (entries.length > MAX_ENTRIES) {
      for (let i = MAX_ENTRIES; i < entries.length; i++) {
        entries[i].remove();
      }
    }
  }

  private formatTimestamp(ts: string): string {
    try {
      const d = new Date(ts);
      if (isNaN(d.getTime())) {
        // Fallback: if just "HH:MM:SS", return as-is
        return ts;
      }
      return d.toLocaleTimeString(undefined, { hour12: false });
    } catch {
      return ts;
    }
  }

  private handleEntryContextMenu(e: Event): void {
    const me = e as MouseEvent;
    const target = me.target as HTMLElement;
    const entry = target.closest<HTMLElement>(".repo-monitor-entry");
    if (!entry) return;

    const path = entry.dataset.path;
    if (!path) return;

    me.preventDefault();
    // Dispatch to workspace tree's context menu handler
    document.dispatchEvent(
      new CustomEvent("repo-monitor:contextmenu", {
        detail: { path, x: me.clientX, y: me.clientY },
        bubbles: true,
      }),
    );
  }

  private handleEntryClick(e: Event): void {
    const target = e.target as HTMLElement;
    const entry = target.closest<HTMLElement>(".repo-monitor-entry");
    if (!entry) return;

    const path = entry.dataset.path;
    if (!path) return;

    // Dispatch file-open event so viewer opens the file
    document.dispatchEvent(
      new CustomEvent("file-open", { detail: { path }, bubbles: true }),
    );
  }

  private updateStatusBadge(): void {
    if (!this.statusBadge) return;
    const count = this.getEntryCount();
    this.statusBadge.textContent = String(count);
  }

  clear(): void {
    this.container.innerHTML = "";
    this.lastModifyTime.clear();
    this.updateStatusBadge();
  }

  getEntryCount(): number {
    return this.container.querySelectorAll(".repo-monitor-entry").length;
  }
}
