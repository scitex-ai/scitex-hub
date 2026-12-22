/**
 * What a browser keeps of a user's words belongs to that account.
 *
 * The chat and the text inputs keep recent text in localStorage, which outlives
 * a sign-out. Kept under one name for everybody, the next person to sign in on
 * the same computer saw it (found 2026-12-23). So the name carries the account
 * of the page (``data-account-id`` on ``<body>``; "none" when signed out), and
 * entries from before, whose owner nobody knows, are removed.
 */

/** The account this page was made for; it stays when another tab signs in. */
export function pageAccount(): string {
  return document.body?.dataset.accountId || "none";
}

/** The name *key* is kept under for this page's account. */
export function accountKey(key: string): string {
  return `${key}@${pageAccount()}`;
}

/** Told to the server with a question, so it can refuse a page of another account. */
export function accountHeader(): Record<string, string> {
  const id = document.body?.dataset.accountId;
  return id ? { "X-Page-Account": id } : {};
}

/** Remove entries kept without an account: those named *isOld*. */
export function forgetUnowned(isOld: (key: string) => boolean): void {
  try {
    for (const key of Object.keys(localStorage)) {
      if (isOld(key)) localStorage.removeItem(key);
    }
  } catch {
    /* storage unavailable: nothing is kept either */
  }
}
