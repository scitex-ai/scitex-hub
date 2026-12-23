/**
 * Wait for a project's setup without loading the page again and again.
 *
 * The page asks in the background and loads once, when the server no longer
 * answers "Retry-After". Until then the visitor can type in peace.
 */

const waiting = document.querySelector<HTMLElement>("[data-project-preparing]");

async function stillPreparing(): Promise<boolean> {
  try {
    const answer = await fetch(window.location.href, {
      method: "HEAD",
      headers: { Accept: "text/html" },
      cache: "no-store",
      redirect: "manual",
    });
    return answer.headers.has("Retry-After");
  } catch {
    return true; // no connection just now: ask again
  }
}

export async function waitUntilReady(
  seconds: number,
  load: () => void = () => window.location.reload(),
): Promise<void> {
  do {
    await new Promise((done) => setTimeout(done, seconds * 1000));
  } while (await stillPreparing());
  load();
}

if (waiting) void waitUntilReady(Number(waiting.dataset.askAgainSeconds));
