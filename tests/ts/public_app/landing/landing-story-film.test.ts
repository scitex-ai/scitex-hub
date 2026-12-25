/** When the film of the first page begins to load (landing-story-film.js). */
import { afterEach, describe, expect, it, vi } from "vitest";

const SCRIPT = "../../../../apps/infra/public_app/static/public_app/js/landing-story-film.js";

type Watcher = { margin: string; see: (inView: boolean) => void; done: boolean };

/** The page with its film. jsdom has no layout: the test says what is in view. */
async function open({ calm = false, saveData = false } = {}) {
  document.body.innerHTML = `<div data-story-film><video controls preload="none"></video>
    <button data-story-film-play hidden></button>
    <button data-story-film-pause hidden aria-label="Pause" data-resume="Go on"><i></i></button></div>`;
  const watchers: Watcher[] = [];
  vi.stubGlobal("matchMedia", () => ({ matches: calm }));
  vi.stubGlobal("navigator", { connection: { saveData } });
  vi.stubGlobal("IntersectionObserver", class {
    watcher: Watcher;
    constructor(told: (entries: { isIntersecting: boolean }[]) => void, options: { rootMargin?: string }) {
      this.watcher = { margin: options.rootMargin ?? "", see: (inView) => told([{ isIntersecting: inView }]), done: false };
      watchers.push(this.watcher);
    }
    observe() {}
    disconnect() { this.watcher.done = true; }
  });
  vi.resetModules();
  await import(SCRIPT);
  return { video: document.querySelector("video")!, near: watchers.find((one) => one.margin) };
}

afterEach(() => vi.unstubAllGlobals());

describe("the film of the first page", () => {
  it("loads nothing while it is far away", async () => {
    const { video, near } = await open();
    near!.see(false);
    expect([near!.margin, video.preload, near!.done]).toEqual(["100% 0px", "none", false]);
  });

  it("loads its beginning, not all of it, when it is one screen away", async () => {
    const { video, near } = await open();
    near!.see(true);
    expect([video.preload, near!.done]).toEqual(["metadata", true]);
  });

  it.each([{ calm: true }, { saveData: true }])("loads nothing before it plays for %o", async (wish) => {
    const { video, near } = await open(wish);
    expect([near, video.preload]).toEqual([undefined, "none"]);
  });
});
