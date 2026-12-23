/**
 * A half-written message survives a reload of the page, in this tab.
 *
 * The page of a new project loads once more when its setup ends, and what was
 * typed until then was lost (found 2026-12-23). The text is kept when the page
 * goes away and taken back by the next page of the same tab.
 */

import { accountKey } from "../../utils/account-storage";
import { growComposer, visibleComposer } from "./composer-keys";

interface Draft {
  id: string;
  text: string;
  focused: boolean;
}

/** The agent panel is a frame of the same tab and shares its storage. */
function draftKey(): string {
  return accountKey(`scitex_ai_draft:${window.top === window ? "page" : "panel"}`);
}

function takeBack(): void {
  const kept = sessionStorage.getItem(draftKey());
  sessionStorage.removeItem(draftKey());
  if (!kept) return;
  const { id, text, focused } = JSON.parse(kept) as Draft;
  const input = document.getElementById(id);
  // Text typed before this script ran stays.
  if (!(input instanceof HTMLTextAreaElement) || input.value) return;
  input.value = text;
  growComposer(input);
  if (!focused) return;
  input.focus();
  input.setSelectionRange(text.length, text.length);
}

/** Only the box in view: the hidden one still holds what was sent from it. */
function keep(): void {
  const input = visibleComposer();
  if (!input?.value.trim()) return;
  const draft: Draft = {
    id: input.id,
    text: input.value,
    focused: document.activeElement === input,
  };
  sessionStorage.setItem(draftKey(), JSON.stringify(draft));
}

export function keepMessageDraft(): void {
  takeBack();
  window.addEventListener("pagehide", keep);
}
