/**
 * Agent panel — the embedded chat URL and its navigation guard.
 */

import { describe, expect, it } from "vitest";

import {
  embedUrl,
  parentNavigationUrl,
} from "@/components/_site-dock/chat-float";

describe("agent panel embed", () => {
  it("passes the page under the panel to the embedded chat", () => {
    expect(embedUrl("/apps/writer/", "Writer")).toBe(
      "/chat/?embed=1&ctx_path=%2Fapps%2Fwriter%2F&ctx_title=Writer",
    );
  });

  it("promotes a same-origin embed link to a top-level navigation", () => {
    expect(
      parentNavigationUrl(
        "/accounts/settings/ai-providers/?next=%2Fchat%2F",
        "https://scitex.ai",
      ),
    ).toBe("/accounts/settings/ai-providers/?next=%2Fchat%2F");
  });

  it("refuses external and non-http embed navigation", () => {
    expect([
      parentNavigationUrl("https://example.com/steal", "https://scitex.ai"),
      parentNavigationUrl("javascript:alert(1)", "https://scitex.ai"),
    ]).toEqual([null, null]);
  });
});
