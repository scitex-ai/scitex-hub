/**
 * "Notifications on this device": what each device is shown, and what a press does.
 *
 * jsdom has no Push API, so these tests give the page small objects in its
 * place and a real local server for the Hub's API.
 */

import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { fingerprint } from "../../../apps/infra/push_app/static/push_app/ts/_device";
import { showHint } from "../../../apps/infra/push_app/static/push_app/ts/hint";
import {
  deviceName,
  wireSection,
} from "../../../apps/infra/push_app/static/push_app/ts/settings";

const IPHONE =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1";
const LINUX = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130 Safari/537.36";
const KEY = "BAEC"; // four bytes are enough for these objects
const ENDPOINT = "https://web.push.apple.com/abc";

interface Browser {
  permission: string;
  answer: string;
  subscription: any;
  subscribed: number;
  unsubscribed: number;
}

let browser: Browser;
let server: Server;
let calls: string[];
const originalFetch = globalThis.fetch;

function define(target: object, name: string, value: unknown) {
  Object.defineProperty(target, name, { configurable: true, value });
}

function subscriptionFor(bytes: number[]) {
  return {
    endpoint: ENDPOINT,
    options: { applicationServerKey: new Uint8Array(bytes).buffer },
    toJSON: () => ({ endpoint: ENDPOINT, keys: { p256dh: "p", auth: "a" } }),
    unsubscribe: async () => {
      browser.unsubscribed += 1;
      browser.subscription = null;
      return true;
    },
  };
}

function useBrowser(agent: string, { standalone = false, push = true } = {}) {
  define(navigator, "userAgent", agent);
  define(navigator, "standalone", standalone);
  const registration = {
    pushManager: {
      getSubscription: async () => browser.subscription,
      subscribe: async () => {
        browser.subscribed += 1;
        browser.subscription = subscriptionFor([4, 1, 2]);
        return browser.subscription;
      },
    },
  };
  define(navigator, "serviceWorker", {
    getRegistration: async () => registration,
    ready: Promise.resolve(registration),
  });
  if (push) define(window, "PushManager", class {});
  else delete (window as any).PushManager;
  define(window, "Notification", {
    get permission() {
      return browser.permission;
    },
    requestPermission: async () => browser.answer,
  });
}

async function section(prints: string[] = []): Promise<HTMLElement> {
  document.body.innerHTML = `
    <input name="csrfmiddlewaretoken" value="t">
    <div id="s" data-push-key="${KEY}" data-push-devices="${prints.join(" ")}">
      ${["home-screen", "unsupported", "blocked", "on", "off"]
        .map((s) => `<p data-push-state="${s}" hidden></p>`)
        .join("")}
      <button data-push-allow></button>
      <p data-push-message="sent" hidden></p>
      <p data-push-message="failed" hidden></p>
      ${prints
        .map(
          (p, i) => `<li data-push-device="d${i}" data-push-fingerprint="${p}">
            <span data-push-this hidden></span>
            <button data-push-test></button><button data-push-remove></button></li>`,
        )
        .join("")}
    </div>`;
  return document.getElementById("s")!;
}

const visible = (root: HTMLElement, name: string) =>
  Array.from(root.querySelectorAll<HTMLElement>(`[data-${name}]`))
    .filter((p) => !p.hidden)
    .map((p) => p.getAttribute(`data-${name}`));

async function press(root: HTMLElement, selector: string) {
  const button = root.querySelector<HTMLButtonElement>(selector)!;
  button.click();
  while (button.disabled) await new Promise((r) => setTimeout(r, 5));
}

beforeEach(async () => {
  browser = {
    permission: "default",
    answer: "granted",
    subscription: null,
    subscribed: 0,
    unsubscribed: 0,
  };
  calls = [];
  server = createServer((request, response) => {
    calls.push(`${request.method} ${request.url}`);
    const failing = request.url!.includes("/failing");
    response.statusCode = failing ? 500 : request.method === "DELETE" ? 204 : 200;
    response.end(
      request.method === "DELETE" ? undefined : '{"data":{"id":"new"}}',
    );
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  const { port } = server.address() as AddressInfo;
  globalThis.fetch = (url, init) =>
    originalFetch(`http://127.0.0.1:${port}${url}`, init);
});

afterEach(async () => {
  globalThis.fetch = originalFetch;
  await new Promise((done) => server.close(done));
});

describe("what a device is shown", () => {
  it("tells an iPhone in Safari to use the Home Screen", async () => {
    // Arrange
    useBrowser(IPHONE, { push: false });
    const root = await section();
    // Act
    await wireSection(root);
    // Assert
    expect(visible(root, "push-state")).toEqual(["home-screen"]);
  });

  it("offers the button to an iPhone app on the Home Screen", async () => {
    // Arrange
    useBrowser(IPHONE, { standalone: true });
    const root = await section();
    // Act
    await wireSection(root);
    // Assert
    expect(visible(root, "push-state")).toEqual(["off"]);
  });

  it("says so when the browser has no push", async () => {
    // Arrange
    useBrowser(LINUX, { push: false });
    const root = await section();
    // Act
    await wireSection(root);
    // Assert
    expect(visible(root, "push-state")).toEqual(["unsupported"]);
  });

  it("says so when the person refused before", async () => {
    // Arrange
    useBrowser(LINUX);
    browser.permission = "denied";
    const root = await section();
    // Act
    await wireSection(root);
    // Assert
    expect(visible(root, "push-state")).toEqual(["blocked"]);
  });

  it("knows a device that the server notifies", async () => {
    // Arrange
    useBrowser(LINUX);
    browser.subscription = subscriptionFor([4, 1, 2]);
    const root = await section([await fingerprint(ENDPOINT)]);
    // Act
    await wireSection(root);
    // Assert
    expect(visible(root, "push-state")).toEqual(["on"]);
  });

  it("offers the button again when the server forgot the device", async () => {
    // Arrange
    useBrowser(LINUX);
    browser.subscription = subscriptionFor([4, 1, 2]);
    const root = await section(["another"]);
    // Act
    await wireSection(root);
    // Assert
    expect(visible(root, "push-state")).toEqual(["off"]);
  });
});

describe("a press", () => {
  it("allows, adds the device and sends a test", async () => {
    // Arrange
    useBrowser(LINUX);
    const root = await section();
    await wireSection(root, () => calls.push("reload"));
    // Act
    await press(root, "[data-push-allow]");
    // Assert
    expect(calls).toEqual([
      "POST /api/v1/hub/push-subscriptions",
      "POST /api/v1/hub/push-subscriptions/new/test",
      "reload",
    ]);
  });

  it("replaces a subscription made for another key", async () => {
    // Arrange
    useBrowser(LINUX);
    browser.subscription = subscriptionFor([4, 9, 9]);
    const root = await section();
    await wireSection(root, () => {});
    // Act
    await press(root, "[data-push-allow]");
    // Assert
    expect([browser.unsubscribed, browser.subscribed]).toEqual([1, 1]);
  });

  it("adds nothing when the person says no", async () => {
    // Arrange
    useBrowser(LINUX);
    browser.answer = "denied";
    const root = await section();
    await wireSection(root);
    // Act
    await press(root, "[data-push-allow]");
    // Assert
    expect([browser.subscribed, calls]).toEqual([0, []]);
  });

  it("removes this device here and on the server", async () => {
    // Arrange
    useBrowser(LINUX);
    browser.subscription = subscriptionFor([4, 1, 2]);
    const root = await section([await fingerprint(ENDPOINT)]);
    await wireSection(root, () => {});
    // Act
    await press(root, "[data-push-remove]");
    // Assert
    expect([browser.unsubscribed, calls]).toEqual([
      1,
      ["DELETE /api/v1/hub/push-subscriptions/d0"],
    ]);
  });

  it("leaves this browser alone when another device is removed", async () => {
    // Arrange
    useBrowser(LINUX);
    browser.subscription = subscriptionFor([4, 1, 2]);
    const root = await section(["another"]);
    await wireSection(root, () => {});
    // Act
    await press(root, "[data-push-remove]");
    // Assert
    expect(browser.unsubscribed).toBe(0);
  });

  it("says in words that it failed", async () => {
    // Arrange
    useBrowser(LINUX);
    const root = await section(["another"]);
    root.querySelector<HTMLElement>("li")!.dataset.pushDevice = "failing";
    await wireSection(root);
    // Act
    await press(root, "[data-push-test]");
    // Assert
    expect(visible(root, "push-message")).toEqual(["failed"]);
  });
});

describe("the hint on the approval page", () => {
  const hint = (known: string) => {
    document.body.innerHTML = `<p data-push-hint data-push-key="${KEY}" data-push-devices="${known}" hidden></p>`;
    return document.querySelector<HTMLElement>("[data-push-hint]")!;
  };

  it("shows on a device that is not set up", async () => {
    // Arrange
    useBrowser(LINUX);
    const line = hint("");
    // Act
    await showHint();
    // Assert
    expect(line.hidden).toBe(false);
  });

  it("stays away on a device that is", async () => {
    // Arrange
    useBrowser(LINUX);
    browser.subscription = subscriptionFor([4, 1, 2]);
    const line = hint(await fingerprint(ENDPOINT));
    // Act
    await showHint();
    // Assert
    expect(line.hidden).toBe(true);
  });
});

describe("the name of a device", () => {
  it.each([
    [IPHONE, "iPhone"],
    [LINUX, "Linux, Chrome"],
  ])("%s", (agent, expected) => {
    // Arrange
    useBrowser(agent);
    // Act
    const name = deviceName();
    // Assert
    expect(name).toBe(expected);
  });
});
