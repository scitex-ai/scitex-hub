/**
 * Tests for apps/infra/project_app/static/project_app/ts/projects/create.ts
 *
 * Submit feedback on /new/: creating a template project takes seconds, so the
 * click must answer at once (busy button with spinner + label, progress panel)
 * and a second submit must not start a second creation.
 */

import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";

const BUSY_LABEL = "Creating your project…";

function renderForm(): void {
  // The /new/ form as create.html renders it, a name already typed (the
  // server re-render case), so create.ts checks it on load.
  document.body.innerHTML = `
    <form id="create-project-form" method="post" action="/new/">
      <input type="hidden" id="hidden-project-type" value="local" />
      <input type="hidden" id="hidden-template-type" value="minimal" />
      <input id="name" name="name" value="first-study" />
      <div id="name-availability"><span id="availability-icon"></span><span id="availability-message"></span></div>
      <button type="submit" id="create-submit-btn" data-busy-label="${BUSY_LABEL}">Create project</button>
      <div id="create-progress" data-slow-after-seconds="90" data-slow-message="slow" hidden>
        <span id="create-progress-detail"></span>
        <span id="create-progress-seconds">0</span>
      </div>
    </form>`;
}

async function loadPage(): Promise<void> {
  vi.resetModules();
  await import(
    "../../../../apps/infra/project_app/static/project_app/ts/projects/create"
  );
  // The availability check runs after a 500 ms debounce; with no server to
  // answer, create.ts degrades to allowing the submit (the server validates).
  await new Promise((resolve) => setTimeout(resolve, 700));
}

function submit(form: HTMLFormElement): Event {
  const event = new Event("submit", { bubbles: true, cancelable: true });
  form.dispatchEvent(event);
  return event;
}

describe("create project submit feedback", () => {
  let form: HTMLFormElement;
  let button: HTMLButtonElement;

  beforeEach(async () => {
    renderForm();
    await loadPage();
    form = document.getElementById("create-project-form") as HTMLFormElement;
    button = document.getElementById("create-submit-btn") as HTMLButtonElement;
  });

  afterEach(() => {
    document.body.innerHTML = "";
  });

  it("enables the button once the name is accepted", () => {
    expect(button.disabled).toBe(false);
  });

  it("turns the button into a busy spinner with the busy label on submit", () => {
    const event = submit(form);

    expect(event.defaultPrevented).toBe(false);
    expect(button.disabled).toBe(true);
    expect(button.getAttribute("aria-busy")).toBe("true");
    expect(button.textContent).toBe(BUSY_LABEL);
    expect(button.querySelector(".create-submit-spinner")).not.toBeNull();
  });

  it("shows the progress panel on submit", () => {
    submit(form);

    const panel = document.getElementById("create-progress") as HTMLElement;
    expect(panel.hidden).toBe(false);
  });

  it("walks through the plain step texts while the creation runs", () => {
    vi.useFakeTimers();
    try {
      const panel = document.getElementById("create-progress") as HTMLElement;
      panel.dataset.steps = "Copying|Repository|Almost ready";
      panel.dataset.stepSeconds = "3";
      const detail = document.getElementById(
        "create-progress-detail",
      ) as HTMLElement;

      submit(form);
      const first = detail.textContent;
      vi.advanceTimersByTime(3000);
      const second = detail.textContent;
      vi.advanceTimersByTime(30000);
      const last = detail.textContent;

      expect([first, second, last]).toEqual([
        "Copying",
        "Repository",
        "Almost ready",
      ]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("blocks a second submit while the first is running", () => {
    expect(submit(form).defaultPrevented).toBe(false);
    expect(submit(form).defaultPrevented).toBe(true);
  });

  it("restores the button when the page comes back from the back/forward cache", () => {
    submit(form);
    const restored = new Event("pageshow") as PageTransitionEvent;
    Object.defineProperty(restored, "persisted", { value: true });
    window.dispatchEvent(restored);

    expect(button.textContent).toBe("Create project");
    expect(button.hasAttribute("aria-busy")).toBe(false);
    expect(
      (document.getElementById("create-progress") as HTMLElement).hidden,
    ).toBe(true);
  });
});

describe("project name feedback", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    renderForm();
    vi.resetModules();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    document.body.replaceChildren();
  });

  it("keeps remote creation disabled when the name passes but credentials are missing", async () => {
    const form = document.querySelector("form")!;
    form.dataset.missingCredentials = "true";
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
      Response.json({ available: true, message: "Available" }),
    ));
    await import("../../../../apps/infra/project_app/static/project_app/ts/projects/create");
    await vi.advanceTimersByTimeAsync(510);
    expect(document.querySelector("button")!.disabled).toBe(true);
    expect(submit(form).defaultPrevented).toBe(true);
  });

  it.each([" trial", "trial ", "   ", "_trial", "trial_", "trial.", "trial-"])(
    "skips availability until the form accepts %j",
    async (value) => {
      const input = document.querySelector<HTMLInputElement>("#name")!;
      input.pattern = String.raw`[A-Za-z0-9](?:[A-Za-z0-9._\-]{0,98}[A-Za-z0-9])?`;
      const fetch = vi.fn().mockResolvedValue(
        Response.json({ available: true, message: "Available" }),
      );
      vi.stubGlobal("fetch", fetch);
      await import("../../../../apps/infra/project_app/static/project_app/ts/projects/create");
      input.removeAttribute("readonly");
      input.value = value;
      input.dispatchEvent(new Event("input"));
      await vi.advanceTimersByTimeAsync(510);
      expect(input.validity.patternMismatch).toBe(true);
      expect(fetch).not.toHaveBeenCalled();
      expect(input.getAttribute("aria-invalid")).toBe("true");
      expect(document.querySelector("button")!.disabled).toBe(true);
      input.value = "trial_1.0";
      input.dispatchEvent(new Event("input"));
      await vi.advanceTimersByTimeAsync(510);
      expect(fetch).toHaveBeenCalledTimes(1);
      expect(input.hasAttribute("aria-invalid")).toBe(false);
      expect(document.querySelector("button")!.disabled).toBe(false);
    },
  );

  it.each(["offline", "server", "partial"])("shows a warning for %s checks", async (mode) => {
    const message = document.querySelector<HTMLElement>("#availability-message")!;
    message.dataset.unchecked = "未確認";
    const fetch = vi.fn();
    if (mode === "offline") fetch.mockRejectedValue(new Error("offline"));
    else if (mode === "server") fetch.mockResolvedValue(Response.json({}, { status: 503 }));
    else fetch.mockResolvedValue(Response.json({
      available: true, unchecked: true, message: "未確認。残ったファイルを移動します。",
    }));
    vi.stubGlobal("fetch", fetch);
    await import("../../../../apps/infra/project_app/static/project_app/ts/projects/create");
    await vi.advanceTimersByTimeAsync(510);
    expect(message.dataset.state).toBe("warning");
    expect(message.textContent).toContain("未確認");
    if (mode === "partial") expect(message.textContent).toContain("ファイル");
    expect(document.querySelector("button")!.disabled).toBe(false);
    expect(document.querySelector("#name")!.hasAttribute("aria-invalid")).toBe(false);
  });

  it.each(["available", "offline"])("ignores an older %s result after a rejection", async (result) => {
    let finish!: (value: Response) => void;
    let fail!: (error: Error) => void;
    const first = new Promise<Response>((resolve, reject) => {
      finish = resolve;
      fail = reject;
    });
    vi.stubGlobal("fetch", vi.fn().mockReturnValueOnce(first)
      .mockResolvedValueOnce(Response.json({ available: false, message: "Taken" })));
    await import("../../../../apps/infra/project_app/static/project_app/ts/projects/create");
    await vi.advanceTimersByTimeAsync(510);
    const input = document.querySelector<HTMLInputElement>("#name")!;
    const button = document.querySelector<HTMLButtonElement>("#create-submit-btn")!;
    input.value = "second-study";
    input.dispatchEvent(new Event("input"));
    await vi.advanceTimersByTimeAsync(510);
    if (result === "offline") fail(new Error("offline"));
    else finish(Response.json({ available: true, message: "Available" }));
    await vi.advanceTimersByTimeAsync(1);
    expect(button.disabled).toBe(true);
    expect(document.querySelector("#availability-message")!.textContent?.trim()).toBe("Taken");
    expect(input.getAttribute("aria-invalid")).toBe("true");
    input.value = "";
    input.dispatchEvent(new Event("input"));
    expect(input.hasAttribute("aria-invalid")).toBe(false);
    expect(document.querySelector("#availability-message")!.textContent).toBe("");
  });
});

describe("name check without an answer", () => {
  it("gives the button back after five seconds", async () => {
    renderForm();
    const realFetch = globalThis.fetch;
    // A server that never answers; only the signal ends the request.
    globalThis.fetch = ((_url: string, options: RequestInit) =>
      new Promise((_resolve, reject) => {
        options.signal?.addEventListener("abort", () => reject(options.signal?.reason));
      })) as typeof fetch;
    try {
      await loadPage();
      await new Promise((resolve) => setTimeout(resolve, 5200));
      const button = document.getElementById("create-submit-btn") as HTMLButtonElement;
      expect(button.disabled).toBe(false);
    } finally {
      globalThis.fetch = realFetch;
      document.body.innerHTML = "";
    }
  }, 12000);
});
