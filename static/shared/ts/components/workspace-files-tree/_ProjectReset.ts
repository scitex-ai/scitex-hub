/**
 * 「初期状態に戻す」: the pane header's Reset to initial state button.
 *
 * Rendered only where the deployment allows it (SCITEX_HUB_PROJECT_RESET_ENABLED)
 * and for the owner or staff ([data-project-reset], workspace_worktree_pane.html).
 * It runs the Hub operation hub.projects.reset, the same one the AI pane and
 * external agents call:
 *
 *   1. dry run  -> the server answers what would be removed, with the confirm
 *                  text in the user's language (Django i18n);
 *   2. confirm  -> the user reads exactly that and agrees;
 *   3. reset    -> sent with confirm = the project's handle;
 *   4. reload   -> the tree shows the initial files, and the AI pane opens on
 *                  a new conversation (the project's old ones are archived).
 */

import { accountKey } from "../../utils/account-storage";
import { getCsrfToken } from "../../utils/csrf";

export const RESET_URL = "/api/v1/hub/projects/reset";
/**
 * The agent panel's per-page conversation keys (PAGE_SESSION_PREFIX of
 * _global-ai-chat/embed-conversation.ts; a test keeps them equal). Not
 * imported: that module pulls the site dock into the tree's bundle.
 */
export const PANE_CONVERSATION_PREFIX = "stx-agent-conversation:";

interface ResetAnswer {
  ok: boolean;
  data: Record<string, unknown>;
  detail: string;
}

export function callReset(
  project: string,
  body: Record<string, unknown>,
): Promise<ResetAnswer> {
  return postToHub(RESET_URL, { project, ...body });
}

/** One writing call of the Hub's API: its data, or why it was refused. */
export async function postToHub(
  url: string,
  body: Record<string, unknown>,
): Promise<ResetAnswer> {
  const response = await fetch(url, {
    method: "POST",
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": getCsrfToken(),
      "Idempotency-Key": crypto.randomUUID(),
    },
    body: JSON.stringify(body),
  });
  let payload: Record<string, any> = {};
  try {
    payload = await response.json();
  } catch {
    /* an empty or non-JSON answer: reported by status below */
  }
  return {
    ok: response.ok,
    data: (payload.data ?? {}) as Record<string, unknown>,
    detail: String(payload.detail ?? payload.title ?? response.statusText),
  };
}

/** Forget this browser's pane conversations so the reload starts a new one. */
export function forgetPaneConversations(storage: Storage = localStorage): void {
  const keys: string[] = [];
  for (let i = 0; i < storage.length; i++) {
    const key = storage.key(i);
    if (key && key.startsWith(PANE_CONVERSATION_PREFIX)) keys.push(key);
  }
  keys.forEach((key) => storage.removeItem(key));
  storage.removeItem(accountKey("scitex_ai_conversation"));
  try {
    sessionStorage.removeItem("scitex_ai_session_id");
  } catch {
    /* storage unavailable */
  }
}

async function runReset(btn: HTMLButtonElement): Promise<void> {
  const project = btn.dataset.projectReset ?? "";
  const failed = btn.dataset.msgFailed ?? "Reset failed:";
  if (!project) return;
  btn.disabled = true;
  try {
    const plan = await callReset(project, { dry_run: true });
    if (!plan.ok) {
      window.alert(`${failed} ${plan.detail}`);
      return;
    }
    if (!window.confirm(String(plan.data.confirm_text ?? ""))) return;
    const done = await callReset(project, { confirm: project });
    if (!done.ok) {
      window.alert(`${failed} ${done.detail}`);
      return;
    }
    forgetPaneConversations();
    window.location.reload();
  } finally {
    btn.disabled = false;
  }
}

export function wireProjectReset(root: ParentNode = document): void {
  root
    .querySelectorAll<HTMLButtonElement>("button[data-project-reset]")
    .forEach((btn) => {
      if (btn.dataset.wired) return;
      btn.dataset.wired = "1";
      btn.addEventListener("click", () => void runReset(btn));
    });
}
