/** Names and messages that come from files, people or programs are shown as text. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { ImageViewer } from "@console_app/_workspace/editor/viewers/ImageViewer";
import { PdfViewer } from "@console_app/_workspace/editor/viewers/PdfViewer";

const NAMES = ["<img src=x onerror=f()>.csv", "</small><b id=brought>x</b>", "a & b.png"];

afterEach(() => {
  delete (window as { pdfjsLib?: unknown }).pdfjsLib;
  document.body.innerHTML = "";
});

describe("a file that cannot be loaded", () => {
  it.each(NAMES)("names %s in the picture view", (name) => {
    const wrapper = document.createElement("div");
    new ImageViewer().display(wrapper, name, "blob:none");
    wrapper.querySelector("img")!.dispatchEvent(new Event("error"));
    expect([wrapper.querySelector("small")?.textContent, wrapper.querySelectorAll("img, b").length]).toEqual([name, 1]);
  });

  it.each(NAMES)("names %s in the PDF view", async (name) => {
    (window as { pdfjsLib?: unknown }).pdfjsLib = {
      getDocument: () => ({ promise: Promise.reject(new Error("not a PDF")) }),
    };
    const wrapper = document.createElement("div");
    new PdfViewer().display(wrapper, name, "blob:none");
    await vi.waitFor(() => expect(wrapper.querySelector("small")).not.toBeNull());
    expect([wrapper.querySelector("small")?.textContent, wrapper.querySelector("img, b")]).toEqual([name, null]);
  });
});
