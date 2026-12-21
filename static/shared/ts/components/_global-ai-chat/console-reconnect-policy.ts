/**
 * Reconnect policy for the AI-panel console terminal WebSocket.
 *
 * The panel used to reconnect after EVERY close on a fixed 1 s / 3 s delay.
 * When the server declines a terminal for good (no base container, no
 * access, spend cap), that became an endless loop: a new connection, a new
 * server-side failure log and a new "Disconnected" line every few seconds
 * for as long as the page stayed open.
 *
 * Permanent close codes now stop the loop. Every other close backs off
 * exponentially, with a cap and a maximum number of attempts.
 */

/** Close codes after which a new connection would only be refused again. */
export const PERMANENT_CLOSE_CODES: ReadonlySet<number> = new Set([
  4000, // authentication required
  4001, // access denied
  4002, // project not found
  4003, // terminal unavailable on this server
  4402, // monthly spend cap reached
  4403, // account restricted
  4409, // workspace stopped: only the user's Start may start it
]);

/** The workspace is stopped (idle stop, Stop, Delete). */
export const WORKSPACE_STOPPED_CLOSE_CODE = 4409;

export const RECONNECT_BASE_DELAY_MS = 3000;
export const RECONNECT_MAX_DELAY_MS = 60000;
export const RECONNECT_MAX_ATTEMPTS = 8;

/**
 * Delay before reconnect attempt number `attempt` (0-based) after a close
 * with `code`, or `null` when the client must stop reconnecting.
 */
export function nextReconnectDelay(code: number, attempt: number): number | null {
  if (PERMANENT_CLOSE_CODES.has(code)) return null;
  if (attempt >= RECONNECT_MAX_ATTEMPTS) return null;
  return Math.min(
    RECONNECT_BASE_DELAY_MS * Math.pow(2, attempt),
    RECONNECT_MAX_DELAY_MS,
  );
}

/** Short status line for a close the client will not retry. */
export function stoppedReconnectMessage(code: number): string {
  if (code === 4003) return "Terminal is not available on this server yet.";
  if (code === WORKSPACE_STOPPED_CLOSE_CODE)
    return "Your SciTeX Workspace is stopped. Press Enter to start it.";
  if (PERMANENT_CLOSE_CODES.has(code)) return "Terminal connection refused.";
  return "Terminal disconnected. Reopen the console to try again.";
}

/** Minimal xterm surface for {@link startOnEnter}. */
interface KeyTerminal {
  onData(cb: (data: string) => void): { dispose(): void };
}

/**
 * Call ``start`` once, when the user presses Enter in ``terminal``.
 *
 * A stopped workspace is started (and billed) only by the user. A page load
 * or a reconnect never starts it; pressing Enter on the "stopped" line does.
 */
export function startOnEnter(terminal: KeyTerminal, start: () => void): void {
  const sub = terminal.onData((data) => {
    if (data !== "\r") return;
    sub.dispose();
    start();
  });
}
