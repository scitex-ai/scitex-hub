/** Shows the hint of push_app/keeper_hint.html while this device gets no notifications. */

import { pageData, thisDevice } from "./_device";

export async function showHint(root: ParentNode = document): Promise<void> {
  const hint = root.querySelector<HTMLElement>("[data-push-hint]");
  if (!hint) return;
  const { serverKey, known } = pageData(hint);
  const { state } = await thisDevice(serverKey, known);
  hint.hidden = state === "on" || state === "unsupported";
}

void showHint();
