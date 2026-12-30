/**
 * The line "Loading the assistant…" over the panel's conversation frame.
 *
 * The frame's `load` event waits for every picture and font of the
 * conversation. One slow file kept a finished chat hidden and locked for as
 * long as it took, and a frame that never answered left the line for ever
 * (measured on 2026-12-25). So the line goes as soon as the conversation itself
 * is ready, and after LATE_MS it offers to try again.
 */

/** From then on the line offers "Try again"; the frame may still arrive. */
export const LATE_MS = 20_000;
const LOOK_MS = 200;

export interface ChatLoading {
  /** The frame is about to get a new document. */
  start(): void;
  /** Nothing is loading any more. */
  stop(): void;
}

function documentOf(frame: HTMLIFrameElement): Document | null {
  try {
    return frame.contentDocument;
  } catch {
    return null; // another site's page
  }
}

export function bindChatLoading(
  frame: HTMLIFrameElement,
  line: HTMLElement | null,
  /** Load the same address once more. */
  retry: () => void,
): ChatLoading {
  const button = line?.querySelector<HTMLElement>("[data-dock-chat-retry]");
  let timer = 0;

  const show = (shown: boolean) => {
    window.clearInterval(timer);
    if (line) line.hidden = !shown;
    if (button) button.hidden = true;
    // The conversation being left takes no more input: it may be another project's.
    frame.inert = shown;
    frame.style.visibility = shown ? "hidden" : "";
  };
  const stop = () => show(false);
  const start = () => {
    show(true);
    // The document being left stays in the frame until the new one arrives.
    const left = documentOf(frame);
    const since = Date.now();
    timer = window.setInterval(() => {
      const current = documentOf(frame);
      if (current !== left && current?.body?.classList.contains("app-ready")) stop();
      else if (button && Date.now() - since >= LATE_MS) button.hidden = false;
    }, LOOK_MS);
  };

  frame.addEventListener("load", () => {
    if (frame.getAttribute("src")) stop();
  });
  button?.addEventListener("click", retry);
  return { start, stop };
}
