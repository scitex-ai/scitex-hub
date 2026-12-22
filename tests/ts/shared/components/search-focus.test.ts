import { expect, it, onTestFinished, vi } from "vitest";

it("keeps Tab inside search as controls appear and results refresh", async () => {
  document.body.innerHTML = `
    <button data-search-open>Search</button>
    <div id="search-modal" hidden>
      <input id="search-modal-input">
      <button data-search-close>Cancel</button>
      <div id="search-modal-results"></div>
    </div>`;
  const input = document.querySelector("input")!;
  const cancel = document.querySelector<HTMLButtonElement>("[data-search-close]")!;
  const scroll = HTMLElement.prototype.scrollIntoView;
  HTMLElement.prototype.scrollIntoView = vi.fn();
  onTestFinished(() => {
    HTMLElement.prototype.scrollIntoView = scroll;
    vi.useRealTimers();
    vi.unstubAllGlobals();
    document.body.replaceChildren();
    document.body.classList.remove("search-modal-open");
  });
  const groups = [{ key: "docs", label: "Docs", results: [{ title: "Help", url: "/help/" }] }];
  vi.stubGlobal("fetch", async () => ({ ok: true, json: async () => ({ groups }) }));
  await import("@/components/search");
  vi.useFakeTimers();
  document.querySelector("button")!.click();

  function tab(shiftKey = false) {
    return document.activeElement!.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Tab", shiftKey, bubbles: true, cancelable: true }),
    );
  }

  const chatShortcut = vi.fn();
  document.addEventListener("keydown", chatShortcut, true);
  onTestFinished(() => document.removeEventListener("keydown", chatShortcut, true));
  const altA = () => new KeyboardEvent("keydown", {
    key: "a", code: "KeyA", altKey: true, bubbles: true, cancelable: true,
  });
  expect(input.dispatchEvent(altA())).toBe(true);
  expect(chatShortcut).not.toHaveBeenCalled();

  // Desktop hides Cancel. With no results the input is the only tab stop.
  expect(tab()).toBe(false);
  expect(tab(true)).toBe(false);
  cancel.getClientRects = () => [new DOMRect()] as unknown as DOMRectList;
  expect(tab(true)).toBe(false);
  expect(document.activeElement).toBe(cancel);
  expect(tab()).toBe(false);
  expect(document.activeElement).toBe(input);
  expect(tab()).toBe(true);

  input.value = "help";
  input.dispatchEvent(new Event("input"));
  await vi.advanceTimersByTimeAsync(200);
  expect(tab(true)).toBe(false);
  expect(document.activeElement).toBe(document.querySelector("a"));
  expect(tab()).toBe(false);
  expect(document.activeElement).toBe(input);

  input.value = "help me";
  input.dispatchEvent(new Event("input"));
  tab(true);
  expect(document.activeElement).toBe(document.querySelector("a"));
  await vi.advanceTimersByTimeAsync(200);
  expect(document.activeElement).toBe(input);

  // Resizing swaps the header buttons while the dialog remains open.
  const original = document.querySelector("button")!;
  original.disabled = true;
  const replacement = document.createElement("button");
  replacement.dataset.searchOpen = "";
  replacement.getClientRects = () => [new DOMRect()] as unknown as DOMRectList;
  document.body.append(replacement);
  input.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  expect(document.activeElement).toBe(replacement);
  chatShortcut.mockClear();
  replacement.dispatchEvent(altA());
  expect(chatShortcut).toHaveBeenCalledOnce();
});
