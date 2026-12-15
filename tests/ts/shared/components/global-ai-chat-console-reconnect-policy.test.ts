/** The AI-panel console stops reconnecting on permanent declines and backs off otherwise. */

import { describe, expect, it } from "vitest";

import {
  RECONNECT_BASE_DELAY_MS,
  RECONNECT_MAX_ATTEMPTS,
  RECONNECT_MAX_DELAY_MS,
  nextReconnectDelay,
  stoppedReconnectMessage,
} from "@/components/_global-ai-chat/console-reconnect-policy";

describe("nextReconnectDelay", () => {
  it.each([4000, 4001, 4002, 4003, 4402, 4403])(
    "stops on permanent close code %i",
    (code) => {
      expect(nextReconnectDelay(code, 0)).toBeNull();
    },
  );

  it("waits the base delay before the first retry of a transient close", () => {
    expect(nextReconnectDelay(1006, 0)).toBe(RECONNECT_BASE_DELAY_MS);
  });

  it("doubles the delay on each further attempt", () => {
    expect(nextReconnectDelay(1006, 2)).toBe(RECONNECT_BASE_DELAY_MS * 4);
  });

  it("caps the delay", () => {
    expect(nextReconnectDelay(1011, RECONNECT_MAX_ATTEMPTS - 1)).toBe(
      RECONNECT_MAX_DELAY_MS,
    );
  });

  it("stops after the maximum number of attempts", () => {
    expect(nextReconnectDelay(1006, RECONNECT_MAX_ATTEMPTS)).toBeNull();
  });

  it("never retries on a fixed short interval", () => {
    const delays = Array.from({ length: RECONNECT_MAX_ATTEMPTS }, (_, i) =>
      nextReconnectDelay(1006, i),
    );
    expect(new Set(delays).size).toBeGreaterThan(1);
  });
});

describe("stoppedReconnectMessage", () => {
  it("explains an unavailable terminal", () => {
    expect(stoppedReconnectMessage(4003)).toBe(
      "Terminal is not available on this server yet.",
    );
  });
});
