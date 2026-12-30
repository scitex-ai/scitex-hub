/**
 * Client-side funnel events: a delegated click listener on [data-funnel-event].
 * Server-confirmed steps are covered by
 * tests/apps/accounts_app/test_umami_funnel_events.py.
 */
import { afterEach, describe, expect, it } from "vitest";

import { funnelEventFor } from "../../static/shared/ts/utils/analytics";

type Tracked = { name: string; data?: Record<string, unknown> };

function installUmami(): Tracked[] {
  const calls: Tracked[] = [];
  window.umami = {
    track: (name: string, data?: Record<string, unknown>) => {
      calls.push({ name, data });
    },
  };
  return calls;
}

afterEach(() => {
  document.body.innerHTML = "";
  delete window.umami;
});

describe("funnel click events", () => {
  it("reports the attribute's event when a nested child is clicked", () => {
    // Arrange
    const calls = installUmami();
    document.body.innerHTML =
      '<button data-funnel-event="credit_purchase_started" data-funnel-prop-pack="pack-10"><span id="inner">Buy</span></button>';
    // Act
    document.getElementById("inner")!.click();
    // Assert
    expect(calls).toEqual([
      { name: "credit_purchase_started", data: { pack: "pack-10" } },
    ]);
  });

  it("drops identifying property values", () => {
    // Arrange
    document.body.innerHTML =
      '<a id="a" data-funnel-event="credit_purchase_started" data-funnel-prop-who="someone@example.test">x</a>';
    // Act
    const hit = funnelEventFor(document.getElementById("a"));
    // Assert
    expect(hit).toEqual({ name: "credit_purchase_started", data: {} });
  });

  it("does nothing and does not throw when Umami is not loaded", () => {
    // Arrange
    document.body.innerHTML =
      '<button id="b" data-funnel-event="credit_purchase_started">Buy</button>';
    // Act
    const click = () => document.getElementById("b")!.click();
    // Assert
    expect(click).not.toThrow();
  });

  it("ignores clicks outside any funnel element", () => {
    // Arrange
    document.body.innerHTML = '<p id="p">text</p>';
    // Act
    const hit = funnelEventFor(document.getElementById("p"));
    // Assert
    expect(hit).toBeNull();
  });
});
