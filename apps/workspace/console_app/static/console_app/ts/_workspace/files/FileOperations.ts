/**
 * File Operations Manager
 * Handles file CRUD operations (Create, Read, Update, Delete)
 */

import { showToast } from "@/utils/ui";

import type { EditorConfig, OpenFile } from "../core/types";

const MESSAGES = {
  taken: {
    en: "A file with this name is already there. Choose another name.",
    ja: "同じ名前のファイルがあります。別の名前にしてください。",
  },
  notCreated: {
    en: "The file could not be created.",
    ja: "ファイルを作成できませんでした。",
  },
} as const;

function say(key: keyof typeof MESSAGES): void {
  const ja = (document.documentElement.lang || "en").startsWith("ja");
  showToast(MESSAGES[key][ja ? "ja" : "en"], "error");
}

export class FileOperations {
  private config: EditorConfig;

  constructor(config: EditorConfig) {
    this.config = config;
  }

  async loadFile(
    filePath: string,
  ): Promise<{ content: string; success: boolean }> {
    if (!this.config.currentProject) {
      return { content: "", success: false };
    }

    try {
      const projectId = this.config.currentProject?.id;
      const response = await fetch(
        `/api/workspace/file-content/${encodeURIComponent(filePath)}?project_id=${projectId}`,
        {
          method: "GET",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": this.config.csrfToken,
          },
        },
      );

      if (!response.ok) {
        const text = await response.text().catch(() => "(unreadable)");
        console.error(
          `[FileOperations] HTTP ${response.status} loading file:`,
          text.slice(0, 200),
        );
        return { content: "", success: false };
      }

      const data = await response.json();

      if (data.success) {
        return { content: data.content, success: true };
      } else {
        console.error(
          "[FileOperations] Failed to load file:",
          data.error || data.message || "(no error detail)",
        );
        return { content: "", success: false };
      }
    } catch (err) {
      console.error(
        "[FileOperations] Error loading file:",
        err instanceof Error ? err.message : String(err),
      );
      return { content: "", success: false };
    }
  }

  async saveFile(filePath: string, content: string): Promise<boolean> {
    if (!this.config.currentProject) return false;

    try {
      const response = await fetch(`/apps/console/api/save/`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": this.config.csrfToken,
        },
        body: JSON.stringify({
          project_id: this.config.currentProject?.id,
          path: filePath,
          content: content,
        }),
      });

      const data = await response.json();

      if (data.success) {
        console.log("[FileOperations] File saved:", filePath);
        return true;
      } else {
        console.error("[FileOperations] Save failed:", data.message);
        return false;
      }
    } catch (err) {
      console.error("[FileOperations] Error saving file:", err);
      return false;
    }
  }

  async deleteFile(filePath: string): Promise<boolean> {
    if (!this.config.currentProject) return false;

    try {
      const response = await fetch(`/apps/console/api/delete/`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": this.config.csrfToken,
        },
        body: JSON.stringify({
          project_id: this.config.currentProject?.id,
          path: filePath,
        }),
      });

      const data = await response.json();

      if (data.success) {
        console.log("[FileOperations] File deleted:", filePath);
        return true;
      } else {
        console.error("[FileOperations] Delete failed:", data.message);
        return false;
      }
    } catch (err) {
      console.error("[FileOperations] Error deleting file:", err);
      return false;
    }
  }

  /**
   * Make a new file. A name that is taken is refused and the person is told:
   * saving an empty text under it would empty the file that is there.
   */
  async createFile(filePath: string, content: string = ""): Promise<boolean> {
    const project = this.config.currentProject;
    if (!project) return false;

    try {
      const response = await fetch(
        `/${project.owner}/${project.slug}/api/files/create/`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": this.config.csrfToken,
          },
          body: JSON.stringify({ path: filePath, type: "file", content }),
        },
      );
      const data = await response.json();
      if (data.success) return true;
      say(data.code === "exists" ? "taken" : "notCreated");
      return false;
    } catch (err) {
      console.error("[FileOperations] Error creating file:", err);
      say("notCreated");
      return false;
    }
  }

  async createFolder(folderPath: string): Promise<boolean> {
    if (!this.config.currentProject) return false;

    try {
      // Use command API to create folder via mkdir
      const response = await fetch(`/apps/console/api/command/`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": this.config.csrfToken,
        },
        body: JSON.stringify({
          project_id: this.config.currentProject?.id,
          command: `mkdir -p "${folderPath}"`,
        }),
      });

      const data = await response.json();

      if (data.success) {
        console.log("[FileOperations] Folder created:", folderPath);
        return true;
      } else {
        console.error("[FileOperations] Create folder failed:", data.stderr);
        return false;
      }
    } catch (err) {
      console.error("[FileOperations] Error creating folder:", err);
      return false;
    }
  }

  async renameFile(oldPath: string, newPath: string): Promise<boolean> {
    if (!this.config.currentProject) return false;

    try {
      // Use command API to rename via mv
      const response = await fetch(`/apps/console/api/command/`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": this.config.csrfToken,
        },
        body: JSON.stringify({
          project_id: this.config.currentProject?.id,
          command: `mv "${oldPath}" "${newPath}"`,
        }),
      });

      const data = await response.json();

      if (data.success) {
        console.log("[FileOperations] File renamed:", oldPath, "->", newPath);
        return true;
      } else {
        console.error("[FileOperations] Rename failed:", data.stderr);
        return false;
      }
    } catch (err) {
      console.error("[FileOperations] Error renaming file:", err);
      return false;
    }
  }
}
