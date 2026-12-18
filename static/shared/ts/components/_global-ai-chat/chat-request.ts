/** One chat turn's HTTP request: the page context and the streaming POST. */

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

export function postChatTurn(turn: ChatTurn): Promise<Response> {
  return fetch("/apps/llm/api/chat/stream/", {
    method: "POST",
    // A lost login is a redirect to the login page: keep it visible as such
    // (request-error.ts), never follow it into an HTML page read as a stream.
    redirect: "manual",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": getCsrfToken(),
      "Idempotency-Key": crypto.randomUUID(),
    },
    body: JSON.stringify({
      prompt: turn.prompt,
      destination_id: turn.destinationId,
      context: turn.context,
      history: turn.history,
      ...(turn.images.length > 0 && { attachments: turn.images }),
      ...(turn.modelSwitched && { model_switched: true }),
      ...(turn.confirmToken && { confirm_token: turn.confirmToken }),
    }),
  });
}
