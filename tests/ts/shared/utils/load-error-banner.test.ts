/**
 * Tests for static/shared/ts/utils/load-error-banner.ts
 *
 * The banner is the UX-standard fallback: a failed resource must render an
 * error state, never a blank region. Exercised through real DOM events in
 * jsdom (the module self-initializes on import like theme-switcher).
 */

import { describe, it, expect, vi, beforeEach } from "vitest";

async function importFresh(): Promise<void> {
  vi.resetModules();
  document.body.innerHTML = "";
  await import("@/utils/load-error-banner");
  await new Promise((resolve) => setTimeout(resolve, 0));
}

function banner(): HTMLElement | null {
  return document.getElementById("stx-load-error-banner");
}

describe("load-error-banner", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  it("shows the banner with reload when a script fails to load", async () => {
    await importFresh();
    expect(banner()).toBeNull();
    const script = document.createElement("script");
    script.src = "http://x/static/vite/missing-abc123.js";
    document.body.append(script);
    script.dispatchEvent(new Event("error", { bubbles: false, cancelable: false }));
    // Capture listeners fire synchronously on dispatch.
    const el = banner();
    expect(el).not.toBeNull();
    expect(el?.textContent).toContain("missing-abc123.js");
    expect(el?.textContent).toContain("Reload");
  });

  it("shows once for repeated failures", async () => {
    await importFresh();
    for (let i = 0; i < 3; i++) {
      const link = document.createElement("link");
      document.body.append(link);
      link.dispatchEvent(new Event("error"));
    }
    expect(document.querySelectorAll("#stx-load-error-banner")).toHaveLength(1);
  });

  it("ignores non-resource errors", async () => {
    await importFresh();
    document.body.dispatchEvent(new Event("error"));
    expect(banner()).toBeNull();
  });

  it("reloads on button click", async () => {
    await importFresh();
    const script = document.createElement("script");
    document.body.append(script);
    script.dispatchEvent(new Event("error"));
    const reload = [...(banner()?.querySelectorAll("button") ?? [])].find(
      (b) => b.textContent === "Reload",
    );
    expect(reload).toBeDefined();
    const spy = vi.fn();
    Object.defineProperty(window, "location", {
      value: { reload: spy },
      writable: true,
    });
    reload?.click();
    expect(spy).toHaveBeenCalled();
  });

  it("never blocks inputs beneath it (mobile: pointer-events passthrough)", async () => {
    await importFresh();
    const script = document.createElement("script");
    script.src = "http://x/static/vite/missing-abc123.js";
    document.body.append(script);
    script.dispatchEvent(new Event("error", { bubbles: false, cancelable: false }));
    const el = banner();
    expect(el).not.toBeNull();
    // The fixed box must let taps reach inputs under it. (Asserted
    // on the serialized style attribute with whitespace stripped: jsdom's
    // CSSOM drops these two properties from the .style object, but browsers
    // honor the authored declarations.)
    const styleText = (el?.getAttribute("style") ?? "").replace(/\s+/g, "");
    expect(styleText).toContain("pointer-events:none");
    // ...while both actions stay tappable.
    const buttons = [...(el?.querySelectorAll("button") ?? [])];
    expect(buttons).toHaveLength(2);
    for (const b of buttons) {
      const btnStyle = (b.getAttribute("style") ?? "").replace(/\s+/g, "");
      expect(btnStyle).toContain("pointer-events:auto");
    }
  });

  it("wraps long unbroken resource tokens instead of overflowing", async () => {
    await importFresh();
    const link = document.createElement("link");
    (link as HTMLLinkElement).href =
      "https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;600;700&display=swap";
    document.body.append(link);
    link.dispatchEvent(new Event("error", { bubbles: false, cancelable: false }));
    const el = banner();
    expect(el).not.toBeNull();
    expect(el?.textContent).toContain("css2?family=JetBrains+Mono");
    const wrapStyle = (el?.getAttribute("style") ?? "").replace(/\s+/g, "");
    expect(wrapStyle).toContain("overflow-wrap:anywhere");
    expect(wrapStyle).toContain("word-break:break-word");
  });


  it.each([
    "https://static.cloudflareinsights.com/beacon.min.js",
    "https://static.cloudflareinsights.com/beacon.min.js/vce701823e78c4301a35b7e07294d87301792088814092",
    "https://static.cloudflareinsights.com/beacon.min.js?fixture=analytics",
  ])("ignores optional analytics but still reports the next required script: %s", async (src) => {
    await importFresh();
    const analytics = document.createElement("script");
    analytics.src = src;
    document.body.append(analytics);
    analytics.dispatchEvent(new Event("error"));
    expect(banner()).toBeNull();

    const required = document.createElement("script");
    required.src = "https://scitex.example/static/vite/required-app.js";
    document.body.append(required);
    required.dispatchEvent(new Event("error"));
    expect(banner()?.textContent).toContain("required-app.js");
    expect(document.querySelectorAll("#stx-load-error-banner")).toHaveLength(1);
  });

  it.each([
    "https://scitex.example/static/beacon.min.js",
    "https://static.cloudflareinsights.com.other.example/beacon.min.js",
    "https://static.cloudflareinsights.com/required-app.js",
    "https://challenges.cloudflare.com/turnstile/v0/api.js",
  ])("keeps required and unrelated resource failures visible: %s", async (src) => {
    await importFresh();
    const script = document.createElement("script");
    script.src = src;
    document.body.append(script);
    script.dispatchEvent(new Event("error"));
    expect(banner()?.textContent).toContain(src.split("/").pop());
  });

  it("honors the host's analytics role without consuming a required failure", async () => {
    await importFresh();
    const analytics = document.createElement("script");
    analytics.src = "https://analytics.example/script.js";
    analytics.setAttribute("data-stx-resource-role", "analytics");
    document.body.append(analytics);
    analytics.dispatchEvent(new Event("error"));
    expect(banner()).toBeNull();
    const required = document.createElement("script");
    required.src = "https://scitex.example/required-app.js";
    document.body.append(required);
    required.dispatchEvent(new Event("error"));
    expect(banner()?.textContent).toContain("required-app.js");
  });

  it("ignores an optional stylesheet but still reports a required one", async () => {
    await importFresh();
    const fonts = document.createElement("link");
    fonts.rel = "stylesheet";
    fonts.href = "https://fonts.example/css2?family=Mono";
    fonts.setAttribute("data-stx-resource-role", "optional");
    document.head.append(fonts);
    fonts.dispatchEvent(new Event("error"));
    expect(banner()).toBeNull();
    const layout = document.createElement("link");
    layout.rel = "stylesheet";
    layout.href = "/static/vendor/bootstrap/bootstrap-5.2.3.min.css";
    document.head.append(layout);
    layout.dispatchEvent(new Event("error"));
    expect(banner()?.textContent).toContain("bootstrap-5.2.3.min.css");
  });

  it("keeps an explicitly required application script visible", async () => {
    await importFresh();
    const required = document.createElement("script");
    required.src = "https://scitex.example/required-app.js";
    required.setAttribute("data-stx-resource-role", "application");
    document.body.append(required);
    required.dispatchEvent(new Event("error"));
    expect(banner()?.textContent).toContain("required-app.js");
  });
});

describe("load-error-banner: no page fails silently (2026-12-06)", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
    delete (window as unknown as { __stxLoadErrors?: unknown }).__stxLoadErrors;
    vi.useRealTimers();
  });

  function failScript(src: string): void {
    const s = document.createElement("script");
    s.src = src;
    document.body.append(s);
    s.dispatchEvent(new Event("error"));
  }

  it("sits in the flow right under the site header, pushing content down", async () => {
    await importFresh();
    document.body.insertAdjacentHTML(
      "beforeend",
      '<header class="global-header"></header><main><h1>Title</h1></main>',
    );
    failScript("https://scitex.example/static/vite/app.js");
    const el = banner();
    expect(el?.previousElementSibling?.className).toBe("global-header");
    expect(el?.nextElementSibling?.tagName).toBe("MAIN");
    const style = (el?.getAttribute("style") ?? "").replace(/\s+/g, "");
    expect(style).not.toContain("position:fixed");
    expect(style).not.toContain("bottom:");
  });

  it("goes after the server's messages when there are any", async () => {
    await importFresh();
    document.body.insertAdjacentHTML(
      "beforeend",
      '<header class="global-header"></header><div class="django-messages-container"></div><main></main>',
    );
    failScript("https://scitex.example/static/vite/app.js");
    expect(banner()?.previousElementSibling?.className).toBe("django-messages-container");
  });

  it("goes to the top of the page when there is no site header (embedded tools)", async () => {
    await importFresh();
    document.body.insertAdjacentHTML("beforeend", "<main></main>");
    failScript("https://scitex.example/static/vite/app.js");
    expect(document.body.firstElementChild?.id).toBe("stx-load-error-banner");
  });

  it("says one short thing with one action, and keeps the detail collapsed", async () => {
    await importFresh();
    failScript("https://scitex.example/static/vite/app-123.js");
    const el = banner();
    expect(el?.querySelector("span")?.textContent).toBe("Something on this page failed to load.");
    const details = el?.querySelector("details");
    expect(details?.open).toBe(false);
    expect(details?.textContent).toContain("app-123.js");
    expect(el?.getAttribute("role")).toBe("alert");
  });

  it("uses the translated strings the page provides", async () => {
    document.body.innerHTML =
      '<template id="stx-load-error-strings" data-message="このページの一部を読み込めませんでした。" data-reload="再読み込み" data-dismiss="閉じる" data-details="詳細"></template>';
    vi.resetModules();
    await import("@/utils/load-error-banner");
    failScript("https://scitex.example/static/vite/app.js");
    expect(banner()?.textContent).toContain("このページの一部を読み込めませんでした。");
    expect(banner()?.textContent).toContain("再読み込み");
  });

  it("shows the server's missing-entry marker", async () => {
    document.body.innerHTML =
      '<template data-stx-load-error="missing-entry" data-stx-detail="missing entry: tools_app/password-generator"></template>';
    vi.resetModules();
    await import("@/utils/load-error-banner");
    expect(banner()?.getAttribute("data-kind")).toBe("missing-entry");
    expect(banner()?.textContent).toContain("tools_app/password-generator");
  });

  it("drains errors queued by the inline bootstrap before the module ran", async () => {
    const early = document.createElement("script");
    early.src = "https://cdn.example/lib-1.5.3/qrcode.min.js";
    (window as unknown as { __stxLoadErrors: unknown[] }).__stxLoadErrors = [
      { type: "error", target: early },
    ];
    vi.resetModules();
    document.body.innerHTML = "";
    await import("@/utils/load-error-banner");
    expect(banner()?.textContent).toContain("qrcode.min.js");
  });

  it("turns a press on a control whose script never ran into the banner", async () => {
    await importFresh();
    document.body.insertAdjacentHTML(
      "beforeend",
      '<div id="pwgen" data-stx-needs-js><button id="go">Generate</button></div>',
    );
    (document.getElementById("go") as HTMLButtonElement).click();
    expect(banner()?.getAttribute("data-kind")).toBe("dead-click");
  });

  it("stays quiet when the page script marked its region ready", async () => {
    await importFresh();
    document.body.insertAdjacentHTML(
      "beforeend",
      '<div id="pwgen" data-stx-needs-js data-stx-ready><button id="go">Generate</button></div>',
    );
    (document.getElementById("go") as HTMLButtonElement).click();
    expect(banner()).toBeNull();
  });

  it("reports each occurrence once per page view", async () => {
    await importFresh();
    const seen = vi.fn();
    window.addEventListener("stx:load-error", seen);
    failScript("https://scitex.example/a.js");
    failScript("https://scitex.example/b.js");
    window.removeEventListener("stx:load-error", seen);
    expect(seen).toHaveBeenCalledTimes(1);
    expect(seen.mock.calls[0][0].detail).toEqual({ kind: "resource" });
  });

  it("shows an uncaught start-up error from our own code", async () => {
    await importFresh();
    window.dispatchEvent(
      new ErrorEvent("error", { message: "boom", filename: "https://scitex.example/static/vite/x.js" }),
    );
    expect(banner()?.getAttribute("data-kind")).toBe("error");
  });

  it.each([
    ["an image", () => {
      const img = document.createElement("img");
      img.src = "https://scitex.example/avatar.png";
      document.body.append(img);
      img.dispatchEvent(new Event("error"));
    }],
    ["a preload link", () => {
      const link = document.createElement("link");
      link.rel = "preload";
      link.href = "https://scitex.example/font.woff2";
      document.body.append(link);
      link.dispatchEvent(new Event("error"));
    }],
    ["a browser-extension script", () => failScript("chrome-extension://abc/inject.js")],
    ["an opaque cross-origin 'Script error.'", () =>
      window.dispatchEvent(new ErrorEvent("error", { message: "Script error.", filename: "" }))],
    ["a ResizeObserver notice", () =>
      window.dispatchEvent(new ErrorEvent("error", { message: "ResizeObserver loop limit exceeded", filename: "https://scitex.example/x.js" }))],
    ["an error thrown by an extension", () =>
      window.dispatchEvent(new ErrorEvent("error", { message: "x", filename: "moz-extension://abc/c.js" }))],
  ])("ignores harmless noise: %s", async (_name, act) => {
    await importFresh();
    act();
    expect(banner()).toBeNull();
  });

  it("ignores an aborted request (cancelled navigation)", async () => {
    await importFresh();
    const reason = new DOMException("The user aborted a request.", "AbortError");
    window.dispatchEvent(Object.assign(new Event("unhandledrejection"), { reason }));
    expect(banner()).toBeNull();
  });

  it("ignores everything once the page starts unloading", async () => {
    await importFresh();
    window.dispatchEvent(new Event("pagehide"));
    failScript("https://scitex.example/static/vite/app.js");
    expect(banner()).toBeNull();
  });

  it("ignores uncaught errors after start-up (only resources and dead clicks then)", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: Date.now() });
    await importFresh();
    vi.setSystemTime(Date.now() + 60_000);
    window.dispatchEvent(
      new ErrorEvent("error", { message: "late", filename: "https://scitex.example/x.js" }),
    );
    expect(banner()).toBeNull();
    failScript("https://scitex.example/static/vite/late.js");
    expect(banner()?.textContent).toContain("late.js");
  });
});
