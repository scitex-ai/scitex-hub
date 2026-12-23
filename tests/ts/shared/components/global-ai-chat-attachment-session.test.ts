import { afterEach, expect, it, vi } from "vitest";
import {
  addAttachments,
  clearAttachments,
  beginUpload,
  hasUnresolvedUploads,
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
  const late = attachFiles([new File([], "late.csv")] as unknown as FileList, async () => ["/mock/late.csv"]);
  if (kind === "new") panel.clearConversation();
  else panel.loadSessionMessages([], 2);
  expect(document.querySelector(".stx-shell-ai-attach-chip")).toBeNull();
  addAttachments(["/mock/current.csv"], inputEl);
  expect(await late).toEqual([]);
  expect(pendingAttachments()).toEqual(["/mock/current.csv"]);
  expect(composeMessage("question").modelPrompt).not.toMatch(/previous|late/);
});

it("drops an attached image with the draft", () => {
  // A decoder that has not answered yet: jsdom has none.
  vi.stubGlobal("createImageBitmap", () => new Promise(() => undefined));
  const limits = document.createElement("span");
  Object.assign(limits.dataset, { aiImageLimits: "", images: "4", imageMb: "20" });
  document.body.append(limits);
  const preview = document.createElement("div");
  const picker = document.createElement("input");
  const images = new ImageInputManager(preview, picker);
  Object.defineProperty(picker, "files", {
    value: [new File(["x"], "mock.png", { type: "image/png" })],
  });
  picker.dispatchEvent(new Event("change"));
  expect(images.hasAttachments()).toBe(true);
  images.clearAttachments();
  expect(images.hasAttachments()).toBe(false);
  expect(preview.childElementCount).toBe(0);
});

it("waits for every upload and requires removal of a failed attachment", () => {
  const input = document.createElement("textarea");
  document.body.append(input);
  const first = beginUpload(input, ["first.csv"]);
  const second = beginUpload(input, ["second.csv"]);
  first(["/mock/first.csv"]);
  expect(hasUnresolvedUploads()).toBe(true);
  second([]);
  expect(hasUnresolvedUploads()).toBe(true);
  const alert = document.querySelector('[role="alert"]')!;
  expect(alert.textContent).toContain("second.csv");
  alert.querySelector("button")!.click();
  expect(hasUnresolvedUploads()).toBe(false);
  expect(pendingAttachments()).toEqual(["/mock/first.csv"]);
});

it("ignores late completion after removing an in-flight attachment", () => {
  const input = document.createElement("textarea");
  document.body.append(input);
  const finish = beginUpload(input, ["removed.csv"]);
  document.querySelector<HTMLButtonElement>('[role="status"] button')!.click();
  expect(finish(["/mock/removed.csv"])).toEqual([]);
  expect(hasUnresolvedUploads()).toBe(false);
  expect(pendingAttachments()).toEqual([]);
});

it("keeps identically named uploads distinct when they finish out of order", () => {
  const input = document.createElement("textarea");
  document.body.append(input);
  const first = beginUpload(input, ["sample.csv"]);
  const second = beginUpload(input, ["sample.csv"]);
  const labels = () => Array.from(
    document.querySelectorAll('[role="status"] button'),
    (button) => button.getAttribute("aria-label"),
  );
  expect(labels()).toEqual([
    expect.stringContaining("#1 sample.csv"),
    expect.stringContaining("#2 sample.csv"),
  ]);
  second(["/mock/sample.csv"]);
  expect(labels()).toEqual([expect.stringContaining("#1 sample.csv")]);
  document.querySelector<HTMLButtonElement>('[role="status"] button')!.click();
  expect(first(["/mock/sample_1.csv"])).toEqual([]);
  expect(pendingAttachments()).toEqual(["/mock/sample.csv"]);
  expect(hasUnresolvedUploads()).toBe(false);
});

it("labels the whole selection and blocks a partial upload response", () => {
  const input = document.createElement("textarea");
  document.body.append(input);
  const finish = beginUpload(input, ["alpha.csv", "beta.csv"]);
  const status = document.querySelector('[role="status"]')!;
  expect(status.textContent).toContain("2 files");
  expect(status.getAttribute("title")).toContain("alpha.csv, beta.csv");
  expect(finish(["/mock/alpha.csv"])).toEqual([]);
  expect(pendingAttachments()).toEqual([]);
  expect(hasUnresolvedUploads()).toBe(true);
  const remove = document.querySelector<HTMLButtonElement>('[role="alert"] button')!;
  expect(remove.getAttribute("aria-label")).toContain("2 files alpha.csv, beta.csv");
  remove.click();
  expect(hasUnresolvedUploads()).toBe(false);
});

it("keeps the remove control separate from long filenames and identifies its file", () => {
  const input = document.createElement("textarea");
  document.body.append(input);
  const names = Array.from({ length: 12 }, (_, i) => i + "-dataset".repeat(8) + ".csv");
  const paths = names.map((name) => "/mock/" + name);
  addAttachments(paths, input);
  for (const index of [11, 0, 5]) {
    const chip = document.querySelector(`[title="${names[index]}"]`)!;
    expect(chip.querySelector("span")?.textContent).toContain(names[index]);
    const remove = chip.querySelector("button")!;
    expect(remove.getAttribute("aria-label")).toContain(names[index]);
    expect(remove.getAttribute("aria-label")).not.toContain("/mock/");
    remove.click();
  }
  expect(pendingAttachments()).toEqual(paths.filter((_, i) => ![11, 0, 5].includes(i)));
});

it("keeps keyboard removal on the next file, previous file, then draft", () => {
  const input = document.createElement("textarea");
  input.value = "draft";
  document.body.append(input);
  addAttachments(["/mock/a.csv", "/mock/b.csv", "/mock/c.csv"], input);
  const button = (name: string) =>
    document.querySelector<HTMLButtonElement>(`[title="${name}.csv"] button`)!;
  button("b").focus();
  button("b").click();
  expect(document.activeElement).toBe(button("c"));
  button("c").click();
  expect(document.activeElement).toBe(button("a"));
  button("a").click();
  expect(document.activeElement).toBe(input);
  expect(input.value).toBe("draft");
});

it("returns from failed and in-flight removals without focusing on pointer taps", () => {
  const input = document.createElement("textarea");
  document.body.append(input);
  const finish = beginUpload(input, ["a.csv"]);
  beginUpload(input, ["b.csv"]);
  finish([]);
  const failed = document.querySelector<HTMLButtonElement>('[role="alert"] button')!;
  failed.focus();
  failed.click();
  const uploading = document.querySelector<HTMLButtonElement>('[role="status"] button')!;
  expect(document.activeElement).toBe(uploading);
  uploading.dispatchEvent(new MouseEvent("click", { detail: 1, bubbles: true }));
  expect(document.activeElement).not.toBe(input);
  expect(hasUnresolvedUploads()).toBe(false);
});

it("keeps the same removal target when identical filenames finish out of order", () => {
  const input = document.createElement("textarea");
  document.body.append(input);
  const first = beginUpload(input, ["sample.csv"]);
  const second = beginUpload(input, ["sample.csv"]);
  const button = (title: string) =>
    document.querySelector<HTMLButtonElement>(`[title="${title}"] button`)!;
  button("#1 sample.csv").focus();
  second(["/mock/sample.csv"]);
  expect(document.activeElement).toBe(button("#1 sample.csv"));
  first(["/mock/sample_1.csv"]);
  expect(document.activeElement).toBe(button("sample_1.csv"));
  button("sample_1.csv").click();
  expect(pendingAttachments()).toEqual(["/mock/sample.csv"]);
});

it("keeps focus on a saved file when a later batch fails", () => {
  const input = document.createElement("textarea");
  document.body.append(input);
  addAttachments(["/mock/saved.csv"], input);
  const finish = beginUpload(input, ["other.csv"]);
  const saved = () => document.querySelector<HTMLButtonElement>('[title="saved.csv"] button')!;
  saved().focus();
  finish([]);
  expect(document.activeElement).toBe(saved());
});
