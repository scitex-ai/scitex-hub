/**
 * The Files pane shows what just changed, and which changes the AI made
 * (operator, 2026-12-21: 「ai が何かしたときに feedback が欲しい」).
 * Tree: _ChangeHighlight.ts. Recent feed: _RepoMonitorFeed.ts.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  AGENT_CLASS,
  BADGE_CLASS,
  CHANGED_CLASS,
  HIGHLIGHT_MS,
  changeTarget,
  highlightChanges,
} from "@/components/workspace-files-tree/_ChangeHighlight";
import { RepoMonitorFeed } from "@/components/repo-monitor/_RepoMonitorFeed";
import type { FsEvent } from "@/components/repo-monitor/types";

/** The tree as _TreeRenderer renders it: results/ expanded, data/ collapsed. */
function tree(): HTMLElement {
  const root = document.createElement("div");
  root.innerHTML = `
    <div class="wft-tree">
      <div class="wft-item wft-folder expanded" data-path="results"><span class="wft-name">results</span></div>
      <div class="wft-children expanded">
        <div class="wft-item wft-file" data-path="results/article.md"><span class="wft-name">article.md</span></div>
      </div>
      <div class="wft-item wft-folder" data-path="data"><span class="wft-name">data</span></div>
      <div class="wft-children" style="display: none;">
        <div class="wft-item wft-file" data-path="data/raw.csv"><span class="wft-name">raw.csv</span></div>
      </div>
      <div class="wft-item wft-file" data-path="README.md"><span class="wft-name">README.md</span></div>
    </div>`;
  document.body.appendChild(root);
  return root;
}

function ev(path: string, extra: Partial<FsEvent> = {}): FsEvent {
  return {
    type: "fs_event",
    event: "modify",
    path,
    timestamp: "2026-12-21T16:40:00",
    ...extra,
  };
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  vi.useRealTimers();
  document.body.innerHTML = "";
});

describe("the tree marks changed entries", () => {
  it("marks the AI's change with an AI badge, the person's without", () => {
    // Arrange
    const root = tree();

    // Act
    highlightChanges(
      root,
      [ev("results/article.md", { actor: "agent" }), ev("README.md", { actor: "user" })],
      "AI が更新",
    );
    const article = root.querySelector<HTMLElement>('[data-path="results/article.md"]')!;
    const readme = root.querySelector<HTMLElement>('[data-path="README.md"]')!;

    // Assert
    expect([
      article.classList.contains(CHANGED_CLASS),
      article.classList.contains(AGENT_CLASS),
      article.querySelector(`.${BADGE_CLASS}`)?.getAttribute("title"),
      readme.classList.contains(CHANGED_CLASS),
      readme.classList.contains(AGENT_CLASS),
      readme.querySelector(`.${BADGE_CLASS}`),
    ]).toEqual([true, true, "AI が更新", true, false, null]);
  });

  it("marks the nearest shown folder for a change inside a collapsed one", () => {
    // Arrange
    const root = tree();

    // Act
    const targets = [
      changeTarget(root, "data/raw.csv", "modify"),
      changeTarget(root, "data/new/deep.csv", "create"),
      changeTarget(root, "results/article.md", "delete"),
      changeTarget(root, "gone.txt", "delete"),
    ].map((el) => el?.dataset.path ?? null);

    // Assert
    expect(targets).toEqual(["data", "data", "results", null]);
  });

  it("unmarks after a few seconds", () => {
    // Arrange
    const root = tree();
    highlightChanges(root, [ev("README.md", { actor: "agent" })], "AI");

    // Act
    vi.advanceTimersByTime(HIGHLIGHT_MS);
    const readme = root.querySelector<HTMLElement>('[data-path="README.md"]')!;

    // Assert
    expect([readme.className, readme.querySelector(`.${BADGE_CLASS}`)]).toEqual([
      "wft-item wft-file",
      null,
    ]);
  });

  it("does not mark the recent-files listing sent on connect", () => {
    // Arrange
    const root = tree();

    // Act
    const marked = highlightChanges(root, [ev("README.md", { initial: true })], "AI");

    // Assert
    expect(marked).toEqual([]);
  });
});

describe("the Recent feed marks the AI's changes", () => {
  function monitor(): HTMLElement {
    document.body.innerHTML = `
      <div id="ws-repo-monitor" class="collapsed" data-msg-agent-changed="AI が更新">
        <div id="repo-monitor-header"></div>
        <div id="repo-monitor-feed"></div>
      </div>`;
    return document.getElementById("repo-monitor-feed")!;
  }

  it("labels the AI's entry 「AI が更新」 and lights the header", () => {
    // Arrange
    const feed = new RepoMonitorFeed(monitor());

    // Act
    feed.addEvent(ev("results/article.md", { event: "create", actor: "agent" }));
    const entry = document.querySelector<HTMLElement>(".repo-monitor-entry")!;
    const header = document.getElementById("repo-monitor-header")!;

    // Assert
    expect([
      entry.classList.contains("rm-by-agent"),
      entry.querySelector(".rm-actor")?.textContent,
      entry.classList.contains("rm-flash"),
      header.classList.contains("rm-flash"),
    ]).toEqual([true, "AI が更新", true, true]);
  });

  it.each([
    ["create", "AI が作成"],
    ["modify", "AI が更新"],
    ["delete", "AI が削除"],
    ["move", "AI が移動"],
  ] as const)("names what the AI did: %s is labelled %s", (event, label) => {
    // Arrange
    const feed = new RepoMonitorFeed(monitor());
    const area = document.getElementById("ws-repo-monitor")!;
    Object.assign(area.dataset, {
      msgAgentCreate: "AI が作成",
      msgAgentDelete: "AI が削除",
      msgAgentMove: "AI が移動",
    });

    // Act
    feed.addEvent(ev("results/article.md", { event, actor: "agent" }));

    // Assert
    expect(document.querySelector(".rm-actor")?.textContent).toBe(label);
  });

  it("neither labels nor lights for a change without an actor", () => {
    // Arrange
    const feed = new RepoMonitorFeed(monitor());

    // Act
    feed.addEvent(ev("README.md"));
    const entry = document.querySelector<HTMLElement>(".repo-monitor-entry")!;
    const header = document.getElementById("repo-monitor-header")!;

    // Assert
    expect([
      entry.querySelector(".rm-actor"),
      entry.classList.contains("rm-flash"),
      header.classList.contains("rm-flash"),
    ]).toEqual([null, true, false]);
  });
});
