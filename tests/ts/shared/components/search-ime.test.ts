import { afterEach, expect, it, onTestFinished, vi } from "vitest";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  document.body.replaceChildren();
  document.body.classList.remove("search-modal-open");
});

it("leaves candidate keys to the IME and restores the opener after ordinary Escape", async () => {
  document.body.innerHTML = `
    <button data-search-open>Search</button>
    <div id="search-modal" hidden>
      <input id="search-modal-input">
      <div id="search-modal-results"></div>
    </div>`;
  const opener = document.querySelector("button")!;
  const modal = document.getElementById("search-modal")!;
  const input = document.querySelector("input")!;
  const results = ["文献", "文献一覧"].map((title, i) => ({
    title,
    url: "#result-" + i,
  }));
  vi.stubGlobal("fetch", async () => ({
    ok: true,
    json: async () => ({ groups: [{ key: "papers", label: "Papers", results }] }),
  }));
  // jsdom has no scrolling implementation.
  const scroll = HTMLElement.prototype.scrollIntoView;
  HTMLElement.prototype.scrollIntoView = vi.fn();
  onTestFinished(() => { HTMLElement.prototype.scrollIntoView = scroll; });
  await import("@/components/search");
  vi.useFakeTimers();
  opener.click();
  input.value = "文献";
  input.dispatchEvent(new Event("input"));
  await vi.advanceTimersByTimeAsync(200);
  expect(input.getAttribute("aria-activedescendant")).toBe("search-option-0");

  function press(key: string, options: KeyboardEventInit = {}) {
    return input.dispatchEvent(
      new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...options }),
    );
  }

  for (const key of ["ArrowDown", "ArrowUp", "Enter", "Escape"]) {
    expect(press(key, { isComposing: true })).toBe(true);
  }
  expect(press("Escape", { keyCode: 229 })).toBe(true);
  expect(input.getAttribute("aria-activedescendant")).toBe("search-option-0");
  expect(input.value).toBe("文献");
  expect(modal.hidden).toBe(false);
  expect(press("ArrowDown")).toBe(false);
  expect(input.getAttribute("aria-activedescendant")).toBe("search-option-1");
  expect(press("Escape")).toBe(false);
  expect(modal.hidden).toBe(true);
  expect(document.activeElement).toBe(opener);
});
