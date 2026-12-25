/**
 * Relay of page steps
 *
 * Connects to ws://.../ws/llm/page-steps/ to receive the steps a program in the
 * user's workspace sends (MCP tool ``onsite_ui_action``). A click or a fill
 * among them asks the user first (../ui-action/index.ts).
 */

import { runUIActions, UIActionArgs } from "../ui-action/index";

let ws: WebSocket | null = null;
let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
let reconnectDelay = 3000;
const MAX_RECONNECT_MS = 60000;

function getWsUrl(): string {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${location.host}/ws/llm/page-steps/`;
}

function handleUiAction(data: { steps: unknown[]; delay_ms: number }): void {
  void runUIActions(
    { steps: data.steps, delay_ms: data.delay_ms } as UIActionArgs,
    "workspace",
  );
}

function onMessage(event: MessageEvent): void {
  let data: Record<string, unknown>;
  try {
    data = JSON.parse(event.data as string) as Record<string, unknown>;
  } catch {
    return;
  }

  if (data.type === "ui_action") {
    handleUiAction(data as unknown as { steps: unknown[]; delay_ms: number });
  }
}

function connect(): void {
  if (ws) return;

  ws = new WebSocket(getWsUrl());

  ws.addEventListener("open", () => {
    reconnectDelay = 3000; // Reset backoff on successful connect
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  });

  ws.addEventListener("message", onMessage);

  ws.addEventListener("close", () => {
    ws = null;
    scheduleReconnect();
  });

  ws.addEventListener("error", () => {
    ws?.close();
  });
}

function scheduleReconnect(): void {
  if (reconnectTimer) return;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connect();
  }, reconnectDelay);
  reconnectDelay = Math.min(reconnectDelay * 2, MAX_RECONNECT_MS);
}

/**
 * Initialize the relay of page steps.
 * Call once when the page loads (after authentication).
 */
export function initPageStepsRelay(): void {
  connect();
}
