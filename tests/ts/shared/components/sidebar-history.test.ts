import { expect, it, vi } from "vitest";

it("restores Home and Chat without pushing another entry or replacing drafts", async () => {
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  document.body.dataset.trackModule = "my_projects";
  document.body.innerHTML = `
    <nav id="workspace-sidebar"></nav>
    <div class="workspace-pane" data-pane="module"><textarea>Home</textarea></div>
    <div class="workspace-pane" data-pane="chat"><textarea>Chat</textarea></div>
    <button class="stx-shell-ai-mode-btn" data-mode="chat"></button>`;
  history.replaceState({ module: "home" }, "", "/");
  document.querySelector("button")!.onclick = () =>
    history.replaceState({ ...history.state, aiMode: "chat" }, "");
  await import("@/components/sidebar/index");
  const current = () => document.querySelector(".workspace-pane.active textarea") as HTMLTextAreaElement;
  const push = vi.spyOn(history, "pushState");
  const replace = vi.spyOn(history, "replaceState");
  expect(current().value).toBe("Home");
  document.dispatchEvent(new KeyboardEvent("keydown", { altKey: true, key: "a" }));
  expect(current().value).toBe("Chat");
  const previous = replace.mock.calls.at(-1)![0];
  expect(previous).toEqual({ module: "home", aiMode: "chat", pane: "module" });
  const next = history.state;
  const restore = (state: unknown) => window.dispatchEvent(new PopStateEvent("popstate", { state }));
  current().focus();
  current().setSelectionRange(2, 2);
  restore(previous);
  expect(document.activeElement).toBe(document.body);
  expect(current().value).toBe("Home");
  restore(null);
  restore({ pane: "console" });
  expect(current().value).toBe("Home");
  restore(next);
  expect(document.activeElement).toBe(current());
  expect(current().selectionStart).toBe(2);
  expect(current().value).toBe("Chat");
  expect(push).toHaveBeenCalledTimes(1);
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
