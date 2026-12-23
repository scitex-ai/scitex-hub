/**
 * The settings section "Notifications on this device" (push_app/section.html).
 *
 * The browser may ask for permission only after a press of the button. The
 * texts and the list of devices come from the server; this shows the ones that
 * fit this device and calls /api/v1/hub/push-subscriptions.
 */

import { getCsrfToken } from "@utils/csrf";
import {
  currentSubscription,
  isAppleMobile,
  keyBytes,
  pageData,
  thisDevice,
} from "./_device";

export const DEVICES_URL = "/api/v1/hub/push-subscriptions";

async function api(
  method: "POST" | "DELETE",
  url: string,
  body: Record<string, unknown> = {},
): Promise<Record<string, any>> {
  const response = await fetch(url, {
    method,
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": getCsrfToken(),
      "Idempotency-Key": crypto.randomUUID(),
    },
    body: method === "POST" ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) throw new Error(`${method} ${url}: ${response.status}`);
  return method === "POST" ? (await response.json()).data : {};
}

/** A name to tell one's devices apart, such as "iPhone" or "Windows, Firefox". */
export function deviceName(nav: Navigator = navigator): string {
  const agent = nav.userAgent;
  if (/iPhone/.test(agent)) return "iPhone";
  if (isAppleMobile(nav)) return "iPad";
  const system =
    /(Android|Windows|Macintosh|CrOS|Linux)/.exec(agent)?.[1] ?? "";
  const browser = /Edg/.test(agent)
    ? "Edge"
    : (/(Firefox|Chrome|Safari)/.exec(agent)?.[1] ?? "");
  return [system === "Macintosh" ? "Mac" : system, browser]
    .filter(Boolean)
    .join(", ");
}

/** Ask, subscribe, tell the server, and send a test. False: not allowed. */
export async function allowNotifications(serverKey: string): Promise<boolean> {
  if ((await Notification.requestPermission()) !== "granted") return false;
  const registration = await navigator.serviceWorker.ready;
  let subscription = await currentSubscription(serverKey);
  if (!subscription) {
    // One made for an older key of this server would be refused by the service.
    await (await registration.pushManager.getSubscription())?.unsubscribe();
    subscription = await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: keyBytes(serverKey),
    });
  }
  const { endpoint, keys } = subscription.toJSON();
  const device = await api("POST", DEVICES_URL, {
    endpoint,
    p256dh: keys?.p256dh,
    auth: keys?.auth,
    label: deviceName(),
  });
  await api("POST", `${DEVICES_URL}/${device.id}/test`);
  return true;
}

export async function removeDevice(id: string, isThis: boolean): Promise<void> {
  await api("DELETE", `${DEVICES_URL}/${id}`);
  if (!isThis) return;
  const registration = await navigator.serviceWorker.getRegistration("/");
  await (await registration?.pushManager.getSubscription())?.unsubscribe();
}

function say(section: HTMLElement, message: "sent" | "failed" | ""): void {
  section.querySelectorAll<HTMLElement>("[data-push-message]").forEach((p) => {
    p.hidden = p.dataset.pushMessage !== message;
  });
}

/** Run *work* for a press; the button waits, and a failure is said in words. */
function onPress(
  section: HTMLElement,
  button: HTMLButtonElement | null,
  work: () => Promise<void>,
): void {
  button?.addEventListener("click", async () => {
    button.disabled = true;
    say(section, "");
    try {
      await work();
    } catch (error) {
      console.error("[push]", error);
      say(section, "failed");
    } finally {
      button.disabled = false;
    }
  });
}

export async function wireSection(
  section: HTMLElement,
  reload: () => void = () => window.location.reload(),
): Promise<void> {
  const { serverKey, known } = pageData(section);

  const show = async (): Promise<string> => {
    const device = await thisDevice(serverKey, known);
    section.querySelectorAll<HTMLElement>("[data-push-state]").forEach((p) => {
      p.hidden = p.dataset.pushState !== device.state;
    });
    return device.fingerprint;
  };

  onPress(section, section.querySelector("[data-push-allow]"), async () => {
    if (await allowNotifications(serverKey)) reload();
    else await show();
  });

  const mine = await show();
  section
    .querySelectorAll<HTMLElement>("[data-push-device]")
    .forEach((row) => {
      const id = row.dataset.pushDevice ?? "";
      const isThis = mine !== "" && row.dataset.pushFingerprint === mine;
      const mark = row.querySelector<HTMLElement>("[data-push-this]");
      if (mark) mark.hidden = !isThis;
      onPress(section, row.querySelector("[data-push-test]"), async () => {
        await api("POST", `${DEVICES_URL}/${id}/test`);
        say(section, "sent");
      });
      onPress(section, row.querySelector("[data-push-remove]"), async () => {
        await removeDevice(id, isThis);
        reload();
      });
    });
}

const section = document.querySelector<HTMLElement>("[data-push-section]");
if (section) void wireSection(section);
