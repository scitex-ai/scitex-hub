/**
 * What this device can do about notifications, and whether it gets them now.
 *
 * iOS and iPadOS (16.4 and later) give Web Push only to a site opened from the
 * Home Screen; in a Safari tab the API is missing.
 */

export type DeviceState =
  | "home-screen" // an iPhone or iPad where SciTeX must be added first
  | "unsupported"
  | "blocked"
  | "off"
  | "on";

const APPLE_MOBILE = /iPhone|iPad|iPod/;

export function isAppleMobile(nav: Navigator = navigator): boolean {
  // An iPad says it is a Mac; no Mac has a touch screen.
  return (
    APPLE_MOBILE.test(nav.userAgent) ||
    (/Macintosh/.test(nav.userAgent) && nav.maxTouchPoints > 1)
  );
}

export function openedFromHomeScreen(): boolean {
  return (
    (navigator as any).standalone === true ||
    window.matchMedia?.("(display-mode: standalone)").matches === true
  );
}

function supported(): boolean {
  return (
    "serviceWorker" in navigator &&
    "PushManager" in window &&
    "Notification" in window
  );
}

export function keyBytes(base64url: string): Uint8Array<ArrayBuffer> {
  const text = atob(base64url.replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(text, (c) => c.charCodeAt(0));
}

/** The browser's subscription, if it was made for this server's key. */
export async function currentSubscription(
  serverKey: string,
): Promise<PushSubscription | null> {
  const registration = await navigator.serviceWorker.getRegistration("/");
  const subscription = await registration?.pushManager.getSubscription();
  if (!subscription) return null;
  const used = subscription.options.applicationServerKey;
  const wanted = keyBytes(serverKey);
  const same =
    used !== null &&
    used.byteLength === wanted.length &&
    new Uint8Array(used).every((byte, i) => byte === wanted[i]);
  return same ? subscription : null;
}

/** SHA-256 of the endpoint: how the server names a device without its address. */
export async function fingerprint(endpoint: string): Promise<string> {
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(endpoint),
  );
  return Array.from(new Uint8Array(digest), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
}

export interface ThisDevice {
  state: DeviceState;
  /** Set when the browser has a subscription, known to the server or not. */
  fingerprint: string;
}

/** *known*: the fingerprints of the devices the server would notify. */
export async function thisDevice(
  serverKey: string,
  known: string[],
): Promise<ThisDevice> {
  if (isAppleMobile() && !openedFromHomeScreen()) {
    return { state: "home-screen", fingerprint: "" };
  }
  if (!supported()) return { state: "unsupported", fingerprint: "" };
  if (Notification.permission === "denied") {
    return { state: "blocked", fingerprint: "" };
  }
  const subscription = await currentSubscription(serverKey);
  if (!subscription) return { state: "off", fingerprint: "" };
  const print = await fingerprint(subscription.endpoint);
  return { state: known.includes(print) ? "on" : "off", fingerprint: print };
}

/** The key and the known devices a template wrote on *element*. */
export function pageData(element: HTMLElement): {
  serverKey: string;
  known: string[];
} {
  return {
    serverKey: element.dataset.pushKey ?? "",
    known: (element.dataset.pushDevices ?? "").split(" ").filter(Boolean),
  };
}
