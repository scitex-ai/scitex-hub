import { afterEach, expect, it, vi } from "vitest";
import {
  addAttachments,
  clearAttachments,
  composeMessage,
  pendingAttachments,
} from "@/components/_global-ai-chat/attachments";
import { AIPanelChatMode } from "@/components/_global-ai-chat/chat-mode";
import { attachFiles } from "@/components/_global-ai-chat/composer-keys";
import { ImageInputManager } from "@/components/_global-ai-chat/image-input";

afterEach(() => {
  clearAttachments();
  document.body.replaceChildren();
  vi.unstubAllGlobals();
});

it.each(["new", "saved"])("isolates attachments when opening a %s conversation", async (kind) => {
  const inputEl = document.createElement("textarea");
  inputEl.id = "stx-shell-ai-input";
  const messagesEl = document.createElement("div");
  document.body.append(messagesEl, inputEl);
  const panel = new AIPanelChatMode();
  panel.init({
    messagesEl, inputEl, modelBadge: null, volBars: [],
    sendBtn: null, speakBtn: null, micBtn: null, sttModelSelect: null,
    imagePreviewEl: null, imageFileInput: null, cameraBtn: null, sketchBtn: null,
  }, {}, false);
  addAttachments(["/mock/previous.csv"], inputEl);
  const late = attachFiles({} as FileList, async () => ["/mock/late.csv"]);
  if (kind === "new") panel.clearConversation();
  else panel.loadSessionMessages([], 2);
  expect(document.querySelector(".stx-shell-ai-attach-chip")).toBeNull();
  addAttachments(["/mock/current.csv"], inputEl);
  expect(await late).toEqual([]);
  expect(pendingAttachments()).toEqual(["/mock/current.csv"]);
  expect(composeMessage("question").modelPrompt).not.toMatch(/previous|late/);
});

it("ignores a thumbnail read completed after the draft was cleared", () => {
  let finish!: () => void;
  vi.stubGlobal("FileReader", class {
    result = "data:image/png;base64,AA==";
    onload!: () => void;
    readAsDataURL() { finish = () => this.onload(); }
  });
  const preview = document.createElement("div");
  const picker = document.createElement("input");
  const images = new ImageInputManager(preview, picker);
  Object.defineProperty(picker, "files", {
    value: [new File(["x"], "mock.png", { type: "image/png" })],
  });
  picker.dispatchEvent(new Event("change"));
  images.clearAttachments();
  finish();
  expect(images.hasAttachments()).toBe(false);
  expect(preview.childElementCount).toBe(0);
});
