/**
 * 「無料メッセージ 今日あと 7 回」 above the message box (chat_allowance.html) after
 * each free message (``allowance`` stream events).
 */
export function showMessagesLeft(
  event: Record<string, unknown>,
  doc: Document = document,
): boolean {
  const line = doc.querySelector<HTMLElement>("[data-chat-allowance]");
  const count = line?.querySelector<HTMLElement>(".chat-allowance-count");
  if (!line || !count || typeof event.text !== "string") return false;
  if (typeof event.remaining !== "number") return false;
  count.textContent = event.text;
  line.dataset.remaining = String(event.remaining);
  return true;
}
