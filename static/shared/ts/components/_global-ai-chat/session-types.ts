/** Chat session shapes the sessions API returns, and the CSRF token for its writes. */

import type { ToolStep } from "./tool-tags";

export interface Session {
  id: number;
  title: string;
  share_token: string;
  is_shared: boolean;
  updated_at: string;
  message_count?: number;
  preview?: string;
}

export interface SessionMessage {
  id: number;
  role: "user" | "assistant" | "error";
  text: string;
  history_scope?: string;
  tools_used: Array<string | ToolStep>;
  media: Array<{ type: string; path: string; ext: string }>;
  /** The context the answer's turn used ({} when it was not measured). */
  context_usage?: unknown;
}

export function getCsrf(): string {
  return (
    document.querySelector<HTMLInputElement>("[name=csrfmiddlewaretoken]")
      ?.value ??
    (document.cookie.match(/csrftoken=([^;]+)/)?.[1] || "")
  );
}
