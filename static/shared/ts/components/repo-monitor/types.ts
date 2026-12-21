/**
 * Repository Monitor Component Types
 * Shared type definitions for real-time file change feed
 */

export interface FsEvent {
  type: "fs_event";
  event: "create" | "modify" | "delete" | "move";
  path: string;
  timestamp: string;
  /** Who made the change, when the Hub announced it (file_changes.py):
   *  "agent" (the AI pane, an API/MCP agent) or "user". Absent for changes
   *  only the filesystem watcher saw. */
  actor?: "agent" | "user" | "";
  /** How: "assistant" (the AI pane), "api", "mcp". */
  source?: string;
  /** Part of the recent-files list sent on connect, not a new change. */
  initial?: boolean;
}

export interface FilterConfig {
  respectGitignore: boolean;
  blacklistPatterns: string[];
  whitelistPatterns: string[];
}

export interface MonitorConfig {
  projectId: string;
  username: string;
  slug: string;
}

export type EventCallback = (event: FsEvent) => void;
export type FilterChangeCallback = (filters: FilterConfig) => void;

export const DEFAULT_FILTER_CONFIG: FilterConfig = {
  respectGitignore: true,
  blacklistPatterns: [".*"],
  whitelistPatterns: [],
};
