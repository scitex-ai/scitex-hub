/**
 * The question before a step presses or fills something.
 *
 * It is a modal dialog in its own shadow tree: selectors of the page, and so
 * the steps, do not reach into it, the page's styles do not apply to it, and
 * the browser draws it above everything else. Only a "yes" given here within
 * the time is a yes; closing it, waiting or leaving the page is a no.
 */

import { word } from "../../utils/page-words";
import { PERSON_ONLY, type Wish } from "./target";

/** Who sent the steps: the AI of the chat, or a program in the workspace. */
export type Sender = "ai" | "workspace";

/** The text says "a minute". */
export const ANSWER_WITHIN_MS = 60_000;
/** A yes cannot be given at once: a click or a key may be on its way. */
export const YES_AFTER_MS = 700;

const STYLE = `
  dialog {
    box-sizing: border-box; width: min(30rem, calc(100vw - 2rem));
    max-height: calc(100dvh - 2rem); overflow: auto; padding: 1.25rem;
    font: 1rem/1.5 system-ui, sans-serif; text-align: start;
    color: var(--color-fg-default, #1f2328);
    background: var(--color-canvas-default, #ffffff);
    border: 1px solid var(--color-border-default, #d0d7de); border-radius: 12px;
  }
  dialog::backdrop { background: rgba(0, 0, 0, 0.5); }
  h2 { margin: 0 0 0.5rem; font-size: 1.125rem; }
  p { margin: 0 0 0.75rem; }
  dl { margin: 0 0 0.75rem; }
  dt { font-size: 0.875rem; }
  dd {
    margin: 0.125rem 0 0.75rem; padding: 0.5rem 0.75rem; max-height: 12rem; overflow: auto;
    white-space: pre-wrap; overflow-wrap: anywhere; unicode-bidi: plaintext;
    border: 1px solid var(--color-border-default, #d0d7de); border-radius: 6px;
  }
  dd:first-of-type { font-weight: 600; }
  div { display: flex; flex-wrap: wrap; gap: 0.5rem; justify-content: flex-end; }
  button {
    min-height: 2.75rem; padding: 0.5rem 1rem; font: inherit; cursor: pointer;
    color: inherit; background: transparent;
    border: 1px solid var(--color-border-default, #d0d7de); border-radius: 6px;
  }
  button:disabled { opacity: 0.5; cursor: default; }
  button:focus-visible { outline: 2px solid var(--color-accent-fg, #0969da); outline-offset: 2px; }
`;

const TITLE = { press: "Press this for you?", fill: "Fill this in for you?" };
const INTRO = {
  ai: {
    press: "The AI wants to press this on the page:",
    fill: "The AI wants to fill in this field on the page:",
  },
  workspace: {
    press: "A program in your workspace wants to press this on the page:",
    fill: "A program in your workspace wants to fill in this field on the page:",
  },
};

function part(tag: string, text: string): HTMLElement {
  const element = document.createElement(tag);
  element.textContent = text;
  return element;
}

function button(text: string): HTMLButtonElement {
  const element = document.createElement("button");
  element.type = "button";
  element.textContent = text;
  return element;
}

/** A mark for each character that is not seen or turns the reading order. */
function withMarks(text: string): string {
  return text.replace(/[^\P{C}\n\t]/gu, (c) => {
    const code = c.codePointAt(0) ?? 0;
    return `[U+${code.toString(16).toUpperCase().padStart(4, "0")}]`;
  });
}

function facts(wish: Wish): HTMLElement {
  const list = document.createElement("dl");
  const add = (name: string, text: string): void => {
    if (text) list.append(part("dt", word(name)), part("dd", withMarks(text)));
  };
  add(wish.kind === "press" ? "Button or link" : "Field", wish.name);
  if (wish.kind === "fill") add("Text to fill in", wish.value || word("(empty)"));
  add("Leads to", wish.address);
  add("Under the heading", wish.place);
  return list;
}

/** Ask the person; true only for a "yes" given in the question. */
export function askPerson(
  wish: Wish,
  sender: Sender,
  withinMs: number = ANSWER_WITHIN_MS,
): Promise<boolean> {
  // Nobody sees a question on a page in the background.
  if (document.visibilityState !== "visible") return Promise.resolve(false);

  const host = document.createElement("stx-step-question");
  host.setAttribute(PERSON_ONLY, "");
  // Before any style of the page.
  host.style.setProperty("all", "initial", "important");
  const dialog = document.createElement("dialog");
  const title = part("h2", word(TITLE[wish.kind]));
  title.id = "title";
  dialog.setAttribute("aria-labelledby", title.id);
  const yes = button(word("Yes, this once"));
  yes.disabled = true;
  const no = button(word("No, do not do it"));
  const buttons = document.createElement("div");
  buttons.append(yes, no);
  dialog.append(
    title,
    part("p", word(INTRO[sender][wish.kind])),
    facts(wish),
    part("p", word("Agree only if this is what you want. Without an answer within a minute, nothing is done.")),
    buttons,
  );
  host.attachShadow({ mode: "open" }).append(part("style", STYLE), dialog);
  // The page's own handlers (shortcuts, "click outside") are not for the answer.
  for (const type of ["pointerdown", "mousedown", "click", "keydown", "keyup"]) {
    host.addEventListener(type, (event) => event.stopPropagation());
  }
  document.body.append(host);

  return new Promise<boolean>((resolve) => {
    const answer = (agreed: boolean): void => {
      clearTimeout(limit);
      clearTimeout(ready);
      window.removeEventListener("pagehide", decline);
      host.remove();
      resolve(agreed);
    };
    const decline = (): void => answer(false);
    const limit = setTimeout(decline, withinMs);
    const ready = setTimeout(() => (yes.disabled = false), YES_AFTER_MS);
    window.addEventListener("pagehide", decline);
    no.addEventListener("click", decline);
    yes.addEventListener("click", () => answer(true));
    // Escape, and any other way the browser closes a dialog.
    dialog.addEventListener("close", decline);
    dialog.showModal();
    no.focus();
  });
}
