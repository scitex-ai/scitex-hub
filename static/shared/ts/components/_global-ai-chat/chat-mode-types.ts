/** Types shared by the chat mode and the panel that hosts it. */

export interface AiContext {
  page?: string;
  currentFile?: string;
  project?: string;
  project_slug?: string;
  page_hints?: string[];
  [key: string]: string | string[] | undefined;
}

export interface ChatModeRefs {
  messagesEl: HTMLElement | null;
  inputEl: HTMLTextAreaElement | null;
  sendBtn: HTMLButtonElement | null;
  speakBtn: HTMLButtonElement | null;
  micBtn: HTMLButtonElement | null;
  sttModelSelect: HTMLSelectElement | null;
  modelBadge: HTMLElement | null;
  volBars: HTMLElement[];
  imagePreviewEl: HTMLElement | null;
  imageFileInput: HTMLInputElement | null;
  cameraBtn: HTMLButtonElement | null;
  sketchBtn: HTMLButtonElement | null;
}
