/**
 * sessionStorage helpers for AI Agent conversation persistence.
 */

import type { ContextUsage } from "./context-usage";
import type { ToolStep } from "./tool-tags";

const STORAGE_KEY = "scitex_ai_conversation";
export const MAX_STORED = 40;

export interface MediaRef {
  type: string;
  path: string;
  ext: string;
}

export interface StoredMessage {
  role: "user" | "assistant" | "error" | "note";
  text: string;
  historyScope?: string;
  toolsUsed?: Array<string | ToolStep>;
  media?: MediaRef[];
  contextUsage?: ContextUsage;
  /** Said to an AI that records its use: dropped after this moment (ms). */
  keptUntil?: number;
}

export function saveMessage(msg: StoredMessage): void {
  const stored = loadMessages();
  stored.push(msg);
  if (stored.length > MAX_STORED) stored.splice(0, stored.length - MAX_STORED);
  localStorage.setItem(STORAGE_KEY, JSON.stringify(stored));
}

/** The stored messages; one past its period is deleted here, not shown. */
export function loadMessages(now = Date.now()): StoredMessage[] {
  const stored: StoredMessage[] = JSON.parse(
    localStorage.getItem(STORAGE_KEY) ?? "[]",
  );
  const kept = stored.filter((m) => !m.keptUntil || m.keptUntil > now);
  if (kept.length !== stored.length)
    localStorage.setItem(STORAGE_KEY, JSON.stringify(kept));
  return kept;
}

export function clearMessages(): void {
  localStorage.removeItem(STORAGE_KEY);
}
