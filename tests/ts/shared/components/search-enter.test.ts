/** Enter opens the highlighted result, with the page's global Enter handler loaded as on every page. */
import { afterEach, expect, it, onTestFinished, vi } from "vitest";
import "@/utils/form-enter-handler";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  document.body.replaceChildren();
  document.body.classList.remove("search-modal-open");
});

it("opens the highlighted result on Enter", async () => {
  // Arrange
  document.body.innerHTML = `
    <button data-search-open>Search</button>
    <div id="search-modal" hidden>
      <input id="search-modal-input">
      <div id="search-modal-results"></div>
    </div>`;
  const input = document.querySelector("input")!;
  vi.stubGlobal("fetch", async () => ({
    ok: true,
    json: async () => ({
      groups: [
        {
          key: "apps",
          label: "Apps",
          results: [{ title: "Writer", subtitle: "", url: "#writer", icon: "" }],
        },
      ],
    }),
  }));
  // jsdom has no scrolling implementation.
  const scroll = HTMLElement.prototype.scrollIntoView;
  HTMLElement.prototype.scrollIntoView = vi.fn();
  onTestFinished(() => { HTMLElement.prototype.scrollIntoView = scroll; });
  await import("@/components/search");
  vi.useFakeTimers();
  document.querySelector("button")!.click();
  input.value = "writer";
  input.dispatchEvent(new Event("input"));
  await vi.advanceTimersByTimeAsync(200);
  // Act
  input.dispatchEvent(
    new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }),
  );
  // Assert
  expect(window.location.hash).toBe("#writer");
});
