/**
 * File Upload Handler
 * Handles external file uploads and URL downloads
 */

import type { TreeConfig } from "../types";
import {
  askAboutTakenNames,
  isNamesTaken,
  pageLanguage,
  sendAsking,
  type OnConflict,
} from "../../_taken-names";
import { chooseFiles, filesOfDrop, meant, placeOf } from "./ChosenFiles";

/** The server reads at most 1000 form fields. */
const CHECKED_AT_ONCE = 500;

const TEXTS = {
  en: {
    uploading: (n: number) => `Uploading ${n} file${n > 1 ? "s" : ""}...`,
    uploaded: (n: number, folder: string) =>
      `Added ${n} file${n > 1 ? "s" : ""}${folder ? ` to ${folder}/` : ""}`,
    failed: (n: number, why: string) =>
      `${n} file${n > 1 ? "s were" : " was"} not saved: ${why}`,
    nothing: "Nothing was uploaded",
    downloading: "Downloading...",
    savedAs: (path: string) => `Saved as ${path}`,
  },
  ja: {
    uploading: (n: number) => `${n} 件のファイルをアップロードしています…`,
    uploaded: (n: number, folder: string) =>
      `${folder ? `${folder}/ に ` : ""}${n} 件のファイルを追加しました`,
    failed: (n: number, why: string) =>
      `${n} 件のファイルを保存できませんでした: ${why}`,
    nothing: "アップロードしませんでした",
    downloading: "ダウンロードしています…",
    savedAs: (path: string) => `${path} として保存しました`,
  },
};

interface UploadAnswer {
  success?: boolean;
  path?: string;
  error?: string;
  message?: string;
}

/** The name was free when we looked, and is taken now. */
class TakenMeanwhile extends Error {}

function messageOf(answer: UploadAnswer): string {
  return answer.message || answer.error || "";
}

function reason(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export class FileUpload {
  private config: TreeConfig;
  private getCsrfToken: () => string;
  private refresh: () => Promise<void>;
  private showMessage: (
    message: string,
    type: "success" | "error" | "info",
  ) => void;

  constructor(
    config: TreeConfig,
    getCsrfToken: () => string,
    refresh: () => Promise<void>,
    showMessage?: (message: string, type: "success" | "error" | "info") => void,
  ) {
    this.config = config;
    this.getCsrfToken = getCsrfToken;
    this.refresh = refresh;
    this.showMessage =
      showMessage ||
      ((msg, type) => console.log(`[FileUpload] ${type}: ${msg}`));
  }

  /**
   * Upload files into a folder. When names are taken the person is asked once
   * for all of them, before anything is sent. `true` when all were saved.
   */
  async uploadFiles(
    files: FileList | File[],
    targetPath: string,
  ): Promise<boolean> {
    let todo = meant(files);
    if (todo.length === 0) return false;
    const text = TEXTS[pageLanguage()];
    const pathOf = (file: File): string =>
      targetPath ? `${targetPath}/${placeOf(file)}` : placeOf(file);
    this.showMessage(text.uploading(todo.length), "info");

    let taken: string[];
    try {
      taken = await this.takenNames(todo.map(pathOf));
    } catch (error) {
      this.showMessage(text.failed(todo.length, reason(error)), "error");
      return false;
    }

    let saved = 0;
    let failed = 0;
    let why = "";
    let cancelled = false;
    while (todo.length > 0) {
      const choice = taken.length ? await askAboutTakenNames(taken) : null;
      if (taken.length && !choice) {
        cancelled = true;
        break;
      }
      const sent = new Set<string>();
      const late: File[] = [];
      for (const file of todo) {
        const path = pathOf(file);
        let onConflict: OnConflict | undefined;
        if (choice && taken.includes(path)) {
          // Two files of this upload with one name do not replace each other.
          onConflict = sent.has(path) ? "keep_both" : choice;
        }
        sent.add(path);
        try {
          await this.uploadFile(file, path, onConflict);
          saved++;
        } catch (error) {
          if (error instanceof TakenMeanwhile) {
            late.push(file);
            continue;
          }
          console.error(`[FileUpload] Failed to upload ${file.name}:`, error);
          failed++;
          why = reason(error);
        }
      }
      todo = late;
      taken = [...new Set(late.map(pathOf))];
    }

    if (saved > 0) await this.refresh();
    if (failed > 0) this.showMessage(text.failed(failed, why), "error");
    else if (saved > 0) this.showMessage(text.uploaded(saved, targetPath), "success");
    else this.showMessage(text.nothing, "info");
    return failed === 0 && !cancelled;
  }

  /** Let the person choose files, or a folder, and add them to *folder*. */
  async addFiles(folder: string, wholeFolder = false): Promise<boolean> {
    return this.uploadFiles(await chooseFiles(wholeFolder), folder);
  }

  /** Add what was dropped, folders included, to *folder*. */
  async uploadDrop(data: DataTransfer, folder: string): Promise<boolean> {
    let files: File[];
    try {
      files = await filesOfDrop(data);
    } catch (error) {
      this.showMessage(TEXTS[pageLanguage()].failed(1, reason(error)), "error");
      return false;
    }
    return this.uploadFiles(files, folder);
  }

  private async post(
    endpoint: "upload" | "upload-url",
    body: FormData | string,
  ): Promise<UploadAnswer> {
    const { ownerUsername, projectSlug } = this.config;
    const headers: Record<string, string> = {
      "X-CSRFToken": this.getCsrfToken(),
    };
    if (typeof body === "string") headers["Content-Type"] = "application/json";
    const response = await fetch(
      `/${ownerUsername}/${projectSlug}/api/files/${endpoint}/`,
      { method: "POST", headers, body },
    );
    return response.json();
  }

  /** Those of `paths` that a file has already; throws when a folder has one. */
  private async takenNames(paths: string[]): Promise<string[]> {
    const taken: string[] = [];
    for (let i = 0; i < paths.length; i += CHECKED_AT_ONCE) {
      const form = new FormData();
      form.append("check_only", "1");
      for (const path of paths.slice(i, i + CHECKED_AT_ONCE)) {
        form.append("path", path);
      }
      const answer = await this.post("upload", form);
      if (isNamesTaken(answer) && answer.folders.length === 0) {
        taken.push(...answer.conflicts);
      } else if (!answer.success) {
        throw new Error(messageOf(answer));
      }
    }
    return taken;
  }

  private async uploadFile(
    file: File,
    path: string,
    onConflict?: OnConflict,
  ): Promise<void> {
    const form = new FormData();
    form.append("file", file);
    form.append("path", path);
    if (onConflict) form.append("on_conflict", onConflict);
    const answer = await this.post("upload", form);
    if (isNamesTaken(answer) && answer.folders.length === 0) {
      throw new TakenMeanwhile(path);
    }
    if (!answer.success) throw new Error(messageOf(answer));
  }

  /** Check if URL looks like a downloadable resource */
  isDownloadableUrl(url: string): boolean {
    if (!url.startsWith("http://") && !url.startsWith("https://")) return false;
    // Accept any valid URL - the server will handle content type detection
    return true;
  }

  /** Download file from URL and upload to project */
  async downloadAndUploadFromUrl(
    url: string,
    targetPath: string,
  ): Promise<void> {
    const text = TEXTS[pageLanguage()];
    this.showMessage(text.downloading, "info");

    try {
      // Extract filename from URL or generate one
      let fileName = url.split("/").pop()?.split("?")[0] || "download";
      if (!fileName.includes(".")) {
        fileName += ".bin";
      }

      const data = await sendAsking((onConflict) =>
        this.post(
          "upload-url",
          JSON.stringify({
            url: url,
            path: targetPath ? `${targetPath}/${fileName}` : fileName,
            on_conflict: onConflict,
          }),
        ),
      );
      if (!data) {
        this.showMessage(text.nothing, "info");
      } else if (data.success) {
        this.showMessage(text.savedAs(data.path ?? fileName), "success");
        await this.refresh();
      } else {
        this.showMessage(text.failed(1, messageOf(data)), "error");
      }
    } catch (error) {
      this.showMessage(text.failed(1, reason(error)), "error");
    }
  }
}
