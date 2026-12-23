/**
 * Images pasted into the message box: up to the server's limits, shrunk to the
 * room the request has left, and a message when it does not work.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AIPanelChatMode } from "@/components/_global-ai-chat/chat-mode";
import { initImageCapture } from "@/components/_global-ai-chat/image-capture";
import type { ImageInputManager } from "@/components/_global-ai-chat/image-input";

const LIMIT = 131072;
const PAGE = `
  <span data-ai-image-limits data-request-bytes="${LIMIT}" data-images="4" data-image-mb="20"
    data-text-too-many="4枚まで" data-text-too-big="20 MBまで"
    data-text-unreadable="読み込めません" data-text-no-room="入りきりません"></span>
  <div class="ws-chat-pane"><div class="chat-welcome-input-box">
    <textarea id="chat-welcome-input"></textarea></div></div>
  <div id="stx-shell-ai-messages"></div>
  <div id="stx-shell-ai-image-previews"></div>
  <div class="stx-shell-ai-input-wrap"><textarea id="stx-shell-ai-input"></textarea></div>
  <input type="file" id="picker">`;

const byId = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;

/** A file of *bytes*; a real picture is not needed to count and to measure. */
function image(bytes: number, type = "image/png"): File {
  return new File([new Uint8Array(bytes)], "shot.png", { type });
}

/** Paste *files* as the browser does; returns whether the pane took them. */
function paste(id: string, files: File[]): boolean {
  const event = new Event("paste", { bubbles: true, cancelable: true });
  Object.defineProperty(event, "clipboardData", {
    value: { items: files.map((file) => ({ type: file.type, getAsFile: () => file })) },
  });
  byId(id).dispatchEvent(event);
  return event.defaultPrevented;
}

function refs() {
  return {
    inputEl: byId<HTMLTextAreaElement>("stx-shell-ai-input"),
    imagePreviewEl: byId("stx-shell-ai-image-previews"),
    imageFileInput: byId<HTMLInputElement>("picker"),
    cameraBtn: null,
    sketchBtn: null,
  };
}

const thumbs = () => document.querySelectorAll(".stx-shell-ai-image-thumb").length;
const note = () => document.querySelector('[role="alert"]')?.textContent ?? null;

/**
 * jsdom draws nothing: a browser whose JPEG takes a tenth of a byte per pixel,
 * of a picture of 4000 x 3000 pixels.
 */
function drawingBrowser(): void {
  vi.stubGlobal("createImageBitmap", async () => ({ width: 4000, height: 3000, close() {} }));
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
    fillRect() {},
    drawImage() {},
  } as unknown as null);
  vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation(function (
    this: HTMLCanvasElement,
    done: BlobCallback,
    type?: string,
  ) {
    done(new Blob([new Uint8Array(Math.round((this.width * this.height) / 10))], { type }));
  });
}

beforeEach(() => {
  document.body.innerHTML = PAGE;
  drawingBrowser();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  document.body.innerHTML = "";
});

describe("pasting images", () => {
  it.each(["chat-welcome-input", "stx-shell-ai-input"])("works in %s", (box) => {
    // Arrange
    initImageCapture(refs());
    // Act
    const taken = paste(box, [image(10), image(10)]);
    // Assert
    expect([taken, thumbs(), note()]).toEqual([true, 2, null]);
  });

  it("shows them in the message box the user sees", () => {
    // Arrange
    initImageCapture(refs());
    // Act
    paste("chat-welcome-input", [image(10)]);
    // Assert
    expect(byId("chat-welcome-input").previousElementSibling?.id).toBe(
      "stx-shell-ai-image-previews",
    );
  });

  it("leaves text to the message box", () => {
    // Arrange
    initImageCapture(refs());
    // Act
    const taken = paste("stx-shell-ai-input", [image(10, "text/plain")]);
    // Assert
    expect([taken, thumbs()]).toEqual([false, 0]);
  });

  it("takes no fifth image and says so", () => {
    // Arrange
    initImageCapture(refs());
    paste("stx-shell-ai-input", [image(10), image(10), image(10)]);
    // Act
    paste("stx-shell-ai-input", [image(10), image(10)]);
    // Assert
    expect([thumbs(), note()]).toEqual([3, "4枚まで"]);
  });

  it("draws the preview, so that no address of the file is in the page", () => {
    // Arrange
    initImageCapture(refs());
    // Act
    paste("stx-shell-ai-input", [image(10)]);
    // Assert
    const thumb = document.querySelector(".stx-shell-ai-image-thumb")!;
    expect([thumb.querySelectorAll("canvas").length, thumb.querySelector("[src]")]).toEqual([1, null]);
  });

  it("takes a file back that is no picture, and says so", async () => {
    // Arrange
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    vi.stubGlobal("createImageBitmap", async () => {
      throw new Error("not a picture");
    });
    initImageCapture(refs());
    // Act
    paste("stx-shell-ai-input", [image(10, "image/svg+xml")]);
    await vi.waitFor(() => expect(note()).not.toBeNull());
    // Assert
    expect([thumbs(), note()]).toEqual([0, "読み込めません"]);
  });

  it("takes no image over the size limit and says so", () => {
    // Arrange
    initImageCapture(refs());
    // Act
    paste("stx-shell-ai-input", [image(20 * 1024 * 1024 + 1)]);
    // Assert
    expect([thumbs(), note()]).toEqual([0, "20 MBまで"]);
  });
});

describe("the images of one request", () => {
  function pasted(files: File[]): ImageInputManager {
    const images = initImageCapture(refs())!;
    paste("stx-shell-ai-input", files);
    return images;
  }

  it("go as they are when they fit", async () => {
    // Arrange
    const images = pasted([image(3)]);
    // Act
    const payload = await images.fitInto(1000);
    // Assert
    expect(payload).toEqual([{ mime: "image/png", base64: "AAAA" }]);
  });

  it("are shrunk to the room that is left", async () => {
    // Arrange
    drawingBrowser();
    const images = pasted([image(3_000_000), image(3_000_000), image(3_000_000)]);
    // Act
    const payload = await images.fitInto(30_000);
    // Assert
    expect([payload?.length, 30_000 + JSON.stringify(payload).length <= LIMIT]).toEqual([3, true]);
  });

  it("are not sent when there is no room, and the pane says so", async () => {
    // Arrange
    const images = pasted([image(3_000_000)]);
    // Act
    const payload = await images.fitInto(LIMIT - 5000);
    // Assert
    expect([payload, note(), thumbs()]).toEqual([null, "入りきりません", 1]);
  });

  it("are not sent when the browser cannot read them, and the pane says so", async () => {
    // Arrange
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    vi.stubGlobal("createImageBitmap", async () => {
      throw new DOMException("The source image could not be decoded.");
    });
    const images = pasted([image(3_000_000)]);
    // Act
    const payload = await images.fitInto(1000);
    // Assert
    expect([payload, note()]).toEqual([null, "読み込めません"]);
  });
});

describe("sending a question with images", () => {
  function openChat(): { panel: AIPanelChatMode; bodies: string[] } {
    const modelBadge = document.createElement("span");
    modelBadge.dataset.destinationId = "local";
    const bodies: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init?: RequestInit) => {
        bodies.push(String(init?.body));
        return new Response('data: {"type":"chunk","text":"ok"}\n\ndata: [DONE]\n\n');
      }),
    );
    const panel = new AIPanelChatMode();
    panel.init(
      {
        ...refs(),
        messagesEl: byId("stx-shell-ai-messages"),
        modelBadge,
        volBars: [],
        sendBtn: null,
        speakBtn: null,
        micBtn: null,
        sttModelSelect: null,
      },
      {},
      false,
    );
    return { panel, bodies };
  }

  it("keeps the request inside the server's limit", async () => {
    // Arrange
    drawingBrowser();
    const { panel, bodies } = openChat();
    byId<HTMLTextAreaElement>("stx-shell-ai-input").value = "この図を説明して";
    paste("stx-shell-ai-input", [image(5_000_000), image(5_000_000)]);
    // Act
    await panel.send();
    // Assert
    const bytes = new TextEncoder().encode(bodies[0]).length;
    expect([JSON.parse(bodies[0]).attachments.length, bytes <= LIMIT, bytes > LIMIT / 2]).toEqual([
      2,
      true,
      true,
    ]);
  });

  it("keeps the draft when the images do not fit", async () => {
    // Arrange
    const { panel, bodies } = openChat();
    const input = byId<HTMLTextAreaElement>("stx-shell-ai-input");
    input.value = "あ".repeat(43_000);
    paste("stx-shell-ai-input", [image(5_000_000)]);
    // Act
    await panel.send();
    // Assert
    expect([bodies.length, input.value.length, thumbs(), note()]).toEqual([
      0,
      43_000,
      1,
      "入りきりません",
    ]);
  });
});
