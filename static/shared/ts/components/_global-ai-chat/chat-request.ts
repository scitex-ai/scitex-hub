/** One chat turn's HTTP request: the page context and the streaming POST. */

import { accountHeader } from "../../utils/account-storage";
import { getCsrfToken } from "../../utils/csrf";
import { parentPageControls } from "./page-controls";

export type ChatContext = Record<string, string | string[] | undefined>;

/**
 * Fill the context the server reads: the project, the page hints and, in the
 * floating dock chat, the page under the panel (not /chat/ itself).
 */
export function withPageContext(
  context: ChatContext,
  project: string | null,
  pageHints: string[],
  search: string = window.location.search,
): ChatContext {
  context.project_slug = project || undefined;
  context.page_hints = pageHints;
  const qs = new URLSearchParams(search);
  const ctxPath = qs.get("ctx_path");
  if (ctxPath) {
    context.ctx_path = ctxPath;
    context.ctx_title = qs.get("ctx_title") ?? "";
    context.page = ctxPath;
    // The page's real tabs and buttons: the only ones the model may name.
    context.page_controls = parentPageControls();
  }
  return context;
}

export interface ChatTurn {
  prompt: string;
  destinationId: string;
  context: ChatContext;
  history: unknown[];
  images: unknown[];
  /** Token of a delete/overwrite step the user confirmed in the pane. */
  confirmToken?: string;
  /** The user switched the AI model since the last answer (history kept). */
  modelSwitched?: boolean;
}

/**
 * The Hub operation that answers a confirm card's Cancel
 * (``hub.assistant-confirmations.cancel``, hub_api/_assistant_confirmations.py).
 */
export const DECLINE_URL = "/api/v1/hub/assistant-confirmations/cancel";

/** What the pane shows after its Cancel. */
export interface DeclineResult {
  declined: boolean;
  text: string;
}

/**
 * Decline the stored call waiting on ``token``: the server marks it declined
 * and runs nothing (``{data: {declined, text}}``). A 409 problem means it no
 * longer waited: ``declined`` is false and ``text`` is its ``detail``.
 */
export async function declineConfirmation(token: string): Promise<DeclineResult> {
  const resp = await fetch(DECLINE_URL, {
    method: "POST",
    credentials: "same-origin",
    redirect: "manual",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": getCsrfToken(),
      "Idempotency-Key": crypto.randomUUID(),
    },
    body: JSON.stringify({ token }),
  });
  const body = (await resp.json().catch(() => ({}))) as {
    data?: Partial<DeclineResult>;
    detail?: unknown;
  };
  if (resp.ok && body.data?.declined === true && typeof body.data.text === "string") {
    return { declined: true, text: body.data.text };
  }
  if (resp.status === 409 && typeof body.detail === "string") {
    return { declined: false, text: body.detail };
  }
  throw new Error(`HTTP ${resp.status}`);
}

function turnBody(turn: ChatTurn): string {
  return JSON.stringify({
    prompt: turn.prompt,
    destination_id: turn.destinationId,
    context: turn.context,
    history: turn.history,
    time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    ...(turn.images.length > 0 && { attachments: turn.images }),
    ...(turn.modelSwitched && { model_switched: true }),
    ...(turn.confirmToken && { confirm_token: turn.confirmToken }),
  });
}

/** The size of the turn's request, as the server measures it. */
export function turnBytes(turn: ChatTurn): number {
  return new TextEncoder().encode(turnBody(turn)).length;
}

export function postChatTurn(turn: ChatTurn): Promise<Response> {
  return fetch("/apps/llm/api/chat/stream/", {
    method: "POST",
    // A lost login is a redirect to the login page: keep it visible as such
    // (request-error.ts), never follow it into an HTML page read as a stream.
    redirect: "manual",
    headers: {
      ...accountHeader(),
      "Content-Type": "application/json",
      "X-CSRFToken": getCsrfToken(),
      "Idempotency-Key": crypto.randomUUID(),
    },
    body: turnBody(turn),
  });
}
