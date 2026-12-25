/**
 * sessionStorage helpers for AI Agent conversation persistence.
 */

import type { ContextUsage } from "./context-usage";
import type { ToolStep } from "./tool-tags";
import { accountKey, forgetUnowned } from "../../utils/account-storage";

const STORAGE_KEY = "scitex_ai_conversation";
forgetUnowned((key) => key === STORAGE_KEY);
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
}

export function saveMessage(msg: StoredMessage): void {
  const stored = loadMessages();
  stored.push(msg);
  if (stored.length > MAX_STORED) stored.splice(0, stored.length - MAX_STORED);
  localStorage.setItem(accountKey(STORAGE_KEY), JSON.stringify(stored));
}

export function loadMessages(): StoredMessage[] {
  return JSON.parse(localStorage.getItem(accountKey(STORAGE_KEY)) ?? "[]");
}

export function clearMessages(): void {
  localStorage.removeItem(accountKey(STORAGE_KEY));
}
