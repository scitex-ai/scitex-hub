/**
 * The sign that the AI is at work: the SciTeX icon breathes, a ring turns, and
 * the seconds count, from sending until the answer is complete.
 *
 * Operator, 2026-12-23: waiting without a sign makes one ask whether it runs
 * at all. The old "Thinking" went away with the first event of the answer,
 * and an answer that writes an article takes 15 to 20 seconds after that.
 *
 * It is always the last line of the conversation, under the running steps.
 * The words come from `[data-ai-working]` (assistant_status.html, translated
 * by Django). Styles: assistant-status.css; without motion when the user's
 * system asks for that.
 */

export interface WorkingSign {
  /** Put the sign back under what was added to the conversation since. */
  keepLast(): void;
  remove(): void;
}

function words(): { working: string; second: string } {
  const data = document.querySelector<HTMLElement>("[data-ai-working]")?.dataset;
  return {
    working: data?.aiWorking || "Working…",
    second: data?.second || "s",
  };
}

export function showWorking(messages: HTMLElement): WorkingSign {
  const text = words();
  const sign = document.createElement("div");
  sign.className = "stx-ai-working";
  sign.setAttribute("role", "status");

  const icon = document.createElement("span");
  icon.className = "stx-ai-working-icon";
  icon.setAttribute("aria-hidden", "true");
  const label = document.createElement("span");
  label.textContent = text.working;
  const seconds = document.createElement("span");
  seconds.className = "stx-ai-working-seconds";
  // A screen reader hears "Working…" once, not every second.
  seconds.setAttribute("aria-hidden", "true");
  sign.append(icon, label, seconds);
  messages.append(sign);

  const started = Date.now();
  const tick = () => {
    const passed = Math.floor((Date.now() - started) / 1000);
    seconds.textContent = `${passed} ${text.second}`;
  };
  tick();
  const timer = window.setInterval(tick, 1000);

  return {
    keepLast: () => {
      if (sign.isConnected && messages.lastElementChild !== sign) messages.append(sign);
    },
    remove: () => {
      window.clearInterval(timer);
      sign.remove();
    },
  };
}
