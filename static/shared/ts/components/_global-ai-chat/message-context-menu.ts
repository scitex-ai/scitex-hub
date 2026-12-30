/**
 * Right-click on an answer: "Copy" copies the whole answer (the same as its
 * copy icon). With text selected, the browser's own menu is left alone, so a
 * selection is copied the usual way.
 */

import { ContextMenu } from "@scitex/sdk/ui/ts/app/context-menu";

import { copyWords } from "./message-actions";

function copyButtonOf(target: EventTarget | null): HTMLButtonElement | null {
  if (!(target instanceof Element)) return null;
  const answer = target.closest<HTMLElement>(".stx-shell-ai-msg.assistant");
  return answer?.querySelector<HTMLButtonElement>(
    ":scope > .stx-shell-ai-msg-copy",
  ) ?? null;
}

function hasSelection(): boolean {
  return Boolean(window.getSelection()?.toString().trim());
}

/** Offer "Copy" on right-click over any answer inside ``messagesEl``. */
export function bindAnswerContextMenu(messagesEl: HTMLElement | null): ContextMenu | null {
  if (!messagesEl) return null;
  let button: HTMLButtonElement | null = null;
  const menu = new ContextMenu({
    items: () => [
      {
        label: copyWords().copy,
        icon: "fas fa-copy",
        onSelect: () => button?.click(),
      },
    ],
  });
  messagesEl.addEventListener("contextmenu", (e) => {
    button = copyButtonOf(e.target);
    if (!button || hasSelection()) return;
    e.preventDefault();
    menu.openAt(e.clientX, e.clientY, e.target as HTMLElement);
  });
  return menu;
}
