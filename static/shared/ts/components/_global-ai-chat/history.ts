/**
 * Command history for the AI chat input (bash-style C-p / C-n navigation).
 */

const HISTORY_KEY = "scitex_ai_history";
const MAX_HISTORY = 50;

export function loadHistory(): string[] {
  try {
    const saved = localStorage.getItem(HISTORY_KEY);
    return saved ? (JSON.parse(saved) as string[]) : [];
  } catch {
    return [];
  }
}

/**
 * ``stored`` false: only for this page view. A prompt to an AI that records
 * its use must not stay in the browser past its period.
 */
export function pushHistory(
  history: string[],
  text: string,
  stored = true,
): string[] {
  if (!text || text === history[0]) return history; // deduplicate consecutive
  const next = [text, ...history].slice(0, MAX_HISTORY);
  if (!stored) return next;
  // The stored list, not this page's: that one may hold prompts not to store.
  const saved = [text, ...loadHistory()].slice(0, MAX_HISTORY);
  try {
    localStorage.setItem(HISTORY_KEY, JSON.stringify(saved));
  } catch {
    /* storage full — ignore */
  }
  return next;
}
