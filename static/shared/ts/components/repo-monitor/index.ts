/**
 * Repository Monitor - Orchestrator
 * Wires together client, feed, filter, and resizer components
 *
 * Usage:
 * ```typescript
 * import { initRepoMonitor } from '@shared/components/repo-monitor';
 *
 * initRepoMonitor({
 *   projectId: "42",
 *   username: "test-user",
 *   slug: "my-project",
 * });
 * ```
 */

import { RepoMonitorClient } from "./_RepoMonitorClient";
import { RepoMonitorFeed } from "./_RepoMonitorFeed";
import { RepoMonitorFilter } from "./_RepoMonitorFilter";
import type { MonitorConfig } from "./types";

/**
 * Initialize the full repo monitor (WebSocket client, feed, filter, resizer).
 * Requires a project context.
 */
export function initRepoMonitor(
  config: MonitorConfig,
): RepoMonitorClient | null {
  const feedContainer = document.getElementById("repo-monitor-feed");
  const monitorArea = document.getElementById("ws-repo-monitor");

  if (!feedContainer || !monitorArea) {
    console.warn("[RepoMonitor] Missing required DOM elements — init skipped");
    return null;
  }

  // Vertical resizer is now auto-initialized by the unified resizer system
  // via data-v-resizer attribute on #repo-monitor-resizer

  const client = new RepoMonitorClient(config.projectId);
  const feed = new RepoMonitorFeed(feedContainer);
  const filter = new RepoMonitorFilter(feed);

  // Wire events
  client.onEvent((event) => feed.addEvent(event));
  filter.onFilterChange((filters) => client.reconfigure(filters));

  // Connect and initialize
  client.connect();
  filter.init();

  return client;
}

// Named re-exports for consumers that need individual classes
export { RepoMonitorClient } from "./_RepoMonitorClient";
export { RepoMonitorFeed } from "./_RepoMonitorFeed";
export { RepoMonitorFilter } from "./_RepoMonitorFilter";
export type { FsEvent, FilterConfig, MonitorConfig } from "./types";
