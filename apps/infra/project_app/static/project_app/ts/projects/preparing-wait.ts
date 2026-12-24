/**
 * Wait for a project's setup without loading the page again and again.
 *
 * The page asks in the background and loads once, when the server no longer
 * answers "Retry-After". Until then the visitor can type in peace. After a
 * while the page says what is going on.
 */

/** An answer that takes longer is given up, and asked for again. */
const ANSWER_SECONDS = 10;
const LONG_SECONDS = 20;

const waiting = document.querySelector<HTMLElement>("[data-project-preparing]");

async function stillPreparing(answerSeconds: number): Promise<boolean> {
  try {
    const answer = await fetch(window.location.href, {
      method: "HEAD",
      headers: { Accept: "text/html", "X-Project-Preparing": "ask" },
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout(answerSeconds * 1000),
    });
    return answer.headers.has("Retry-After");
  } catch {
    return true; // no connection or no answer just now: ask again
  }
}

export async function waitUntilReady(
  seconds: number,
  load: () => void = () => window.location.reload(),
  answerSeconds = ANSWER_SECONDS,
): Promise<void> {
  do {
    await new Promise((done) => setTimeout(done, seconds * 1000));
  } while (await stillPreparing(answerSeconds));
  load();
}

/** Say after a while what takes so long. */
export function explainLater(page: HTMLElement, seconds = LONG_SECONDS): void {
  const words = page.querySelector<HTMLElement>("[data-preparing-long]");
  if (words) setTimeout(() => (words.hidden = false), seconds * 1000);
}

if (waiting) {
  explainLater(waiting);
  void waitUntilReady(Number(waiting.dataset.askAgainSeconds));
}
