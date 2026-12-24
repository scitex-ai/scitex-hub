/**
 * The text file open in the editor, and what the person changed in it.
 *
 * Saving is the person's own act (the Save button, Ctrl+S). The text the file
 * had when it was opened goes along, so the server refuses to save over what
 * somebody else, or the AI, wrote meanwhile. Nothing unsaved is dropped without
 * a question.
 */

import { getCsrfToken } from "../../utils/csrf";
import { word } from "../../utils/page-words";
import { showTreeMessage } from "../workspace-files-tree/_handlers/TreeMessageHandler";

const SAVE_URL = "/api/workspace/save-file/";

export interface OpenedFile {
  path: string;
  projectId: string;
  /** The text on the disk, as far as we know. */
  text: string;
}

export type SaveFetch = (url: string, init: RequestInit) => Promise<Response>;

export class Draft {
  private opened: OpenedFile | null = null;
  /** Monaco's version of the saved text: undoing every change gets back to it. */
  private savedVersion = 0;
  private editor: any = null;
  private saving = false;

  constructor(
    private saveButton: HTMLButtonElement | null,
    private send: SaveFetch = (url, init) => fetch(url, init),
  ) {
    saveButton?.addEventListener("click", () => void this.save());
    window.addEventListener("beforeunload", (event) => {
      if (this.changed) event.preventDefault();
    });
  }

  /** The editor shows *file* as it is on the disk; `null`: only to look at. */
  open(editor: any, file: OpenedFile | null): void {
    if (editor !== this.editor) {
      this.editor = editor;
      editor.onDidChangeModelContent(() => this.show());
      const { KeyMod, KeyCode } = (window as any).monaco;
      editor.addCommand(KeyMod.CtrlCmd | KeyCode.KeyS, () => void this.save());
    }
    this.opened = file;
    this.savedVersion = this.version();
    this.show();
  }

  /** Nothing is open any more. */
  forget(): void {
    this.opened = null;
    this.show();
  }

  get changed(): boolean {
    return this.opened !== null && this.version() !== this.savedVersion;
  }

  /** What the editor holds of *path*, when it is open there for editing. */
  textOf(path: string): string | null {
    return this.opened?.path === path ? this.editor.getValue() : null;
  }

  /** Whether another file may take the editor. Asks when something is unsaved. */
  mayLeave(): boolean {
    if (!this.changed) return true;
    const question = word(
      "Your changes to this file are not saved. Leave it without saving?",
    );
    return window.confirm(`${this.opened?.path}\n\n${question}`);
  }

  async save(): Promise<boolean> {
    const file = this.opened;
    if (!file || this.saving || !this.changed) return false;
    const content: string = this.editor.getValue();
    const version = this.version();
    this.saving = true;
    this.show();
    let refused = word("The file could not be saved. Please try again.");
    let saved = false;
    try {
      const response = await this.send(SAVE_URL, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrfToken(),
        },
        body: JSON.stringify({
          project_id: file.projectId,
          path: file.path,
          content,
          opened: file.text,
        }),
      });
      const answer = await response.json();
      saved = response.ok && answer.success === true;
      refused = answer.error || answer.message || refused;
    } catch (error) {
      console.error("[WorkspaceViewer] Saving failed", error);
    }
    this.saving = false;
    if (saved) {
      file.text = content;
      // What was typed meanwhile is still unsaved.
      if (this.opened === file) this.savedVersion = version;
    }
    this.show();
    showTreeMessage(
      saved ? `${word("Saved")}: ${file.path}` : refused,
      saved ? "success" : "error",
    );
    return saved;
  }

  private version(): number {
    return this.editor?.getModel()?.getAlternativeVersionId() ?? 0;
  }

  private show(): void {
    if (!this.saveButton) return;
    this.saveButton.hidden = !this.opened;
    this.saveButton.disabled = this.saving || !this.changed;
  }
}
