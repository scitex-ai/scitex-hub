/**
 * Search History Manager
 *
 * Manages search query history with localStorage persistence
 * and arrow key navigation in input fields.
 */

import { accountKey, forgetUnowned } from "@/utils/account-storage";

const HISTORY_KEY = "scitex_search_history";
forgetUnowned((key) => key === HISTORY_KEY);

export class SearchHistoryManager {
  private history: string[] = [];
  private historyIndex: number = -1;
  private currentInput: string = "";
  private maxHistory: number = 50;
  // Of this page's account: the browser may be shared (account-storage.ts).
  private storageKey: string = accountKey(HISTORY_KEY);
  private inputElement: HTMLInputElement | null = null;

  constructor() {
    this.loadFromStorage();
  }

  private loadFromStorage(): void {
    try {
      const stored = localStorage.getItem(this.storageKey);
      if (stored) {
        this.history = JSON.parse(stored);
      }
    } catch (e) {
      console.warn("[SearchHistory] Failed to load history:", e);
      this.history = [];
    }
  }

  private saveToStorage(): void {
    try {
      localStorage.setItem(this.storageKey, JSON.stringify(this.history));
    } catch (e) {
      console.warn("[SearchHistory] Failed to save history:", e);
    }
  }

  addQuery(query: string): void {
    if (!query.trim()) return;

    // Remove duplicates
    const index = this.history.indexOf(query);
    if (index !== -1) {
      this.history.splice(index, 1);
    }

    // Add to front
    this.history.unshift(query);

    // Limit history size
    if (this.history.length > this.maxHistory) {
      this.history = this.history.slice(0, this.maxHistory);
    }

    this.saveToStorage();
    this.historyIndex = -1;
  }

  attachToInput(input: HTMLInputElement): void {
    this.inputElement = input;

    input.addEventListener("keydown", (e: KeyboardEvent) => {
      if (e.key === "ArrowUp") {
        e.preventDefault();
        this.navigateHistory(1);
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        this.navigateHistory(-1);
      } else if (e.key !== "Enter") {
        // Reset index when typing (not Enter)
        this.historyIndex = -1;
        this.currentInput = input.value;
      }
    });
  }

  private navigateHistory(direction: number): void {
    if (!this.inputElement || this.history.length === 0) return;

    // Save current input if starting navigation
    if (this.historyIndex === -1) {
      this.currentInput = this.inputElement.value;
    }

    // Calculate new index
    const newIndex = this.historyIndex + direction;

    if (newIndex < -1) {
      // Below history, show current input
      this.historyIndex = -1;
      this.inputElement.value = this.currentInput;
    } else if (newIndex >= this.history.length) {
      // At end of history, stay there
      return;
    } else if (newIndex === -1) {
      // Back to current input
      this.historyIndex = -1;
      this.inputElement.value = this.currentInput;
    } else {
      // Navigate in history
      this.historyIndex = newIndex;
      this.inputElement.value = this.history[this.historyIndex];
    }

    // Move cursor to end
    this.inputElement.setSelectionRange(
      this.inputElement.value.length,
      this.inputElement.value.length
    );
  }

  getHistory(): string[] {
    return [...this.history];
  }

  clearHistory(): void {
    this.history = [];
    this.historyIndex = -1;
    this.saveToStorage();
  }
}

// Global singleton instance
export const searchHistory = new SearchHistoryManager();
