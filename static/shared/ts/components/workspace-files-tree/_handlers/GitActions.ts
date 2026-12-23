/**
 * Git Actions Handler for WorkspaceFilesTree
 * Handles git operations: stage, unstage, discard, history, diff
 */

import type { TreeConfig } from "../types";

export class GitActions {
  constructor(
    private config: TreeConfig,
    private getCsrfToken: () => string,
    private refresh: () => Promise<void>,
    private showMessage: (
      message: string,
      type: "success" | "error" | "info",
    ) => void,
  ) {}

  /** Get the base API URL for git operations */
  private getApiUrl(action: string): string {
    return `/${this.config.ownerUsername}/${this.config.projectSlug}/api/git/${action}/`;
  }

  /** Stage files for commit */
  async stage(paths: string | string[]): Promise<boolean> {
    const pathsArray = Array.isArray(paths) ? paths : [paths];
    try {
      const response = await fetch(this.getApiUrl("stage"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": this.getCsrfToken(),
        },
        body: JSON.stringify({ paths: pathsArray }),
      });

      const data = await response.json();
      if (data.success) {
        this.showMessage(
          data.message || `Staged ${pathsArray.length} file(s)`,
          "success",
        );
        await this.refresh();
        return true;
      } else {
        this.showMessage(data.error || "Failed to stage files", "error");
        return false;
      }
    } catch (error) {
      console.error("[GitActions] Stage error:", error);
      this.showMessage("Network error staging files", "error");
      return false;
    }
  }

  /** Unstage files from staging area */
  async unstage(paths: string | string[]): Promise<boolean> {
    const pathsArray = Array.isArray(paths) ? paths : [paths];
    try {
      const response = await fetch(this.getApiUrl("unstage"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": this.getCsrfToken(),
        },
        body: JSON.stringify({ paths: pathsArray }),
      });

      const data = await response.json();
      if (data.success) {
        this.showMessage(
          data.message || `Unstaged ${pathsArray.length} file(s)`,
          "success",
        );
        await this.refresh();
        return true;
      } else {
        this.showMessage(data.error || "Failed to unstage files", "error");
        return false;
      }
    } catch (error) {
      console.error("[GitActions] Unstage error:", error);
      this.showMessage("Network error unstaging files", "error");
      return false;
    }
  }

  /** Discard changes to files */
  async discard(paths: string | string[]): Promise<boolean> {
    const pathsArray = Array.isArray(paths) ? paths : [paths];

    try {
      const response = await fetch(this.getApiUrl("discard"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": this.getCsrfToken(),
        },
        body: JSON.stringify({ paths: pathsArray }),
      });

      const data = await response.json();
      if (data.success) {
        this.showMessage(
          data.message || `Discarded changes to ${pathsArray.length} file(s)`,
          "success",
        );
        await this.refresh();
        return true;
      } else {
        this.showMessage(data.error || "Failed to discard changes", "error");
        return false;
      }
    } catch (error) {
      console.error("[GitActions] Discard error:", error);
      this.showMessage("Network error discarding changes", "error");
      return false;
    }
  }

  /** Stage all changes */
  async stageAll(): Promise<boolean> {
    try {
      const response = await fetch(this.getApiUrl("stage-all"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": this.getCsrfToken(),
        },
      });

      const data = await response.json();
      if (data.success) {
        this.showMessage(data.message || "All changes staged", "success");
        await this.refresh();
        return true;
      } else {
        this.showMessage(data.error || "Failed to stage all", "error");
        return false;
      }
    } catch (error) {
      console.error("[GitActions] Stage all error:", error);
      this.showMessage("Network error staging all files", "error");
      return false;
    }
  }

  /** Unstage all changes */
  async unstageAll(): Promise<boolean> {
    try {
      const response = await fetch(this.getApiUrl("unstage-all"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": this.getCsrfToken(),
        },
      });

      const data = await response.json();
      if (data.success) {
        this.showMessage(data.message || "All changes unstaged", "success");
        await this.refresh();
        return true;
      } else {
        this.showMessage(data.error || "Failed to unstage all", "error");
        return false;
      }
    } catch (error) {
      console.error("[GitActions] Unstage all error:", error);
      this.showMessage("Network error unstaging all files", "error");
      return false;
    }
  }

  /** Commit staged changes */
  async commit(message: string, push: boolean = false): Promise<boolean> {
    if (!message.trim()) {
      this.showMessage("Commit message is required", "error");
      return false;
    }

    try {
      const response = await fetch(this.getApiUrl("commit"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": this.getCsrfToken(),
        },
        body: JSON.stringify({ message: message.trim(), push }),
      });

      const data = await response.json();
      if (data.success) {
        // Committed, but the push that was asked for may have failed.
        if (data.push_error) {
          this.showMessage(`${data.message} ${data.push_error}`, "error");
        } else {
          this.showMessage(data.message || "Changes committed", "success");
        }
        await this.refresh();
        return true;
      } else {
        this.showMessage(data.error || "Failed to commit", "error");
        return false;
      }
    } catch (error) {
      console.error("[GitActions] Commit error:", error);
      this.showMessage("Network error committing changes", "error");
      return false;
    }
  }

  /** Push to remote */
  async push(): Promise<boolean> {
    try {
      const response = await fetch(this.getApiUrl("push"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": this.getCsrfToken(),
        },
      });

      const data = await response.json();
      if (data.success) {
        this.showMessage(data.message || "Pushed to remote", "success");
        await this.refresh();
        return true;
      } else {
        this.showMessage(data.error || "Failed to push", "error");
        return false;
      }
    } catch (error) {
      console.error("[GitActions] Push error:", error);
      this.showMessage("Network error pushing to remote", "error");
      return false;
    }
  }

  /** Pull from remote */
  async pull(): Promise<boolean> {
    try {
      const response = await fetch(this.getApiUrl("pull"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": this.getCsrfToken(),
        },
      });

      const data = await response.json();
      if (data.success) {
        this.showMessage(data.message || "Pulled from remote", "success");
        await this.refresh();
        return true;
      } else {
        this.showMessage(data.error || "Failed to pull", "error");
        return false;
      }
    } catch (error) {
      console.error("[GitActions] Pull error:", error);
      this.showMessage("Network error pulling from remote", "error");
      return false;
    }
  }

  /** Get history for a file/directory */
  async getHistory(path: string = "", limit: number = 20): Promise<any[]> {
    try {
      const params = new URLSearchParams({ path, limit: limit.toString() });
      const response = await fetch(`${this.getApiUrl("history")}?${params}`);
      const data = await response.json();

      if (data.success) {
        return data.commits || [];
      } else {
        this.showMessage(data.error || "Failed to get history", "error");
        return [];
      }
    } catch (error) {
      console.error("[GitActions] History error:", error);
      this.showMessage("Network error getting history", "error");
      return [];
    }
  }

  /** Get diff for a file */
  async getDiff(
    path: string = "",
    staged: boolean = false,
  ): Promise<{ diff: string; stat: string } | null> {
    try {
      const params = new URLSearchParams({ path, staged: staged.toString() });
      const response = await fetch(`${this.getApiUrl("diff")}?${params}`);
      const data = await response.json();

      if (data.success) {
        return { diff: data.diff, stat: data.stat };
      } else {
        this.showMessage(data.error || "Failed to get diff", "error");
        return null;
      }
    } catch (error) {
      console.error("[GitActions] Diff error:", error);
      this.showMessage("Network error getting diff", "error");
      return null;
    }
  }

  /** Show history modal for a file */
  async showHistory(path: string): Promise<void> {
    const commits = await this.getHistory(path);
    if (commits.length === 0) {
      this.showMessage("No history found", "info");
      return;
    }

    // Emit event for external modal handling
    this.emitHistoryEvent(path, commits);
  }

  /** Show diff modal for a file */
  async showDiff(path: string, staged: boolean = false): Promise<void> {
    const result = await this.getDiff(path, staged);
    if (!result || !result.diff) {
      this.showMessage("No changes to show", "info");
      return;
    }

    // Emit event for external modal handling
    this.emitDiffEvent(path, result.diff, result.stat);
  }

  /** Emit custom event for history display */
  private emitHistoryEvent(path: string, commits: any[]): void {
    window.dispatchEvent(
      new CustomEvent("git-history-show", {
        detail: { path, commits },
      }),
    );
  }

  /** Emit custom event for diff display */
  private emitDiffEvent(path: string, diff: string, stat: string): void {
    window.dispatchEvent(
      new CustomEvent("git-diff-show", {
        detail: { path, diff, stat },
      }),
    );
  }
}
