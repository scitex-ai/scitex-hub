/** Switch the chat composer into the authorized project terminal. */

import type { TerminalInstance } from "./console-terminal-factory";

const COMPOSERS = "#chat-welcome-input, #stx-shell-ai-input";

export function startsShellMode(event: KeyboardEvent, draft: string): boolean {
  return (
    event.key === "!" &&
    draft.length === 0 &&
    !event.defaultPrevented &&
    !event.isComposing &&
    !event.repeat &&
    !event.ctrlKey &&
    !event.metaKey &&
    !event.altKey
  );
}

export function initChatShell(): void {
  const panel = document.getElementById("chat-shell");
  const pane = panel?.parentElement;
  const projectId = panel?.dataset.projectId;
  const terminalHost = panel?.querySelector<HTMLElement>(
    "[data-chat-shell-terminal]",
  );
  const leave = panel?.querySelector<HTMLButtonElement>(
    "[data-chat-shell-close]",
  );
  const status = panel?.querySelector<HTMLElement>("[data-chat-shell-status]");
  if (!pane || !panel || !projectId || !terminalHost || !leave || !status)
    return;

  let terminal: TerminalInstance | null = null;
  let driver: typeof import("./console-terminal-factory") | null = null;
  let composer: HTMLTextAreaElement | null = null;
  let opening: Promise<void> | null = null;

  function showStatus(state: string): void {
    if (status) status.textContent = status.dataset[state] ?? "";
  }

  function close(): void {
    if (!pane || !panel) return;
    panel.hidden = true;
    pane.classList.remove("chat-shell-open");
    if (terminal) driver?.disconnectInstance(terminal);
    composer?.focus();
  }

  function connect(): void {
    if (!terminal || !leave || !driver) return;
    driver.fitInstance(terminal);
    driver.connectInstance(terminal, (state) => {
      showStatus(state);
      if (state === "connected" && document.activeElement === leave) {
        terminal?.terminal.focus();
      }
    });
  }

  async function open(input: HTMLTextAreaElement): Promise<void> {
    if (!panel || !pane || !leave || !terminalHost || !projectId) return;
    composer = input;
    panel.hidden = false;
    pane.classList.add("chat-shell-open");
    leave.focus();
    if (terminal) {
      connect();
      return;
    }
    showStatus("connecting");
    if (opening) return;
    opening = (async () => {
      try {
        driver = await import("./console-terminal-factory");
        if (panel.hidden) return;
        driver.loadXtermCSS();
        const { Terminal, FitAddon } = await driver.loadXtermModules();
        if (panel.hidden) return;
        terminal = driver.createTerminalInstance(
          terminalHost,
          Terminal,
          FitAddon,
          {
            projectId,
            name: `chat-${crypto.randomUUID()}`,
          },
        );
        if (!terminal) throw new Error("xterm did not load");
        connect();
      } catch (error) {
        showStatus("error");
        console.error(
          "[chat shell] Could not open the project terminal",
          error,
        );
      } finally {
        opening = null;
      }
    })();
    await opening;
  }

  // Only a real keyboard action in the empty composer opens the shell.
  // Pasting, chat history, and agent responses never pass through this path.
  pane.addEventListener(
    "keydown",
    (event) => {
      const input = event.target;
      if (
        !event.isTrusted ||
        !(input instanceof HTMLTextAreaElement) ||
        !input.matches(COMPOSERS) ||
        !startsShellMode(event, input.value)
      )
        return;
      event.preventDefault();
      void open(input);
    },
    true,
  );
  leave.addEventListener("click", close);
  // Sidebar navigation can move the existing AI panel out of the chat pane.
  document.addEventListener("workspace-pane-changed", (event) => {
    if (!panel.hidden && (event as CustomEvent).detail?.pane !== "chat")
      close();
  });
}
