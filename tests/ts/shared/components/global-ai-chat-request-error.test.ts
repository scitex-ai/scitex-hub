/** A refused chat turn: one sentence, and at most one action link that unblocks it. */

import { describe, expect, it } from "vitest";

import { renderErrorBody } from "@/components/_global-ai-chat/request-error";

const VERIFY = "/accounts/settings/profile/#verify-email";

describe("chat error bubble", () => {
  it("offers the verify-email action to an unverified reader", () => {
    // Arrange
    const bubble = document.createElement("div");
    // Act
    renderErrorBody(
      bubble,
      {
        message: "Verify your email to use the assistant",
        action_url: VERIFY,
        action_label: "Send verification code",
      },
      "Request failed",
    );
    // Assert
    const link = bubble.querySelector<HTMLAnchorElement>(".stx-shell-ai-error-action");
    expect([link?.getAttribute("href"), link?.textContent]).toEqual([
      VERIFY,
      "Send verification code",
    ]);
  });

  it("keeps the out-of-allowance sentence without any action link", () => {
    // Arrange
    const bubble = document.createElement("div");
    // Act
    renderErrorBody(
      bubble,
      { message: "You have used today's free messages" },
      "Request failed",
    );
    // Assert
    expect([bubble.textContent, bubble.querySelector("a")]).toEqual([
      "You have used today's free messages",
      null,
    ]);
  });

  it("drops an action that points off the site", () => {
    // Arrange
    const bubble = document.createElement("div");
    // Act
    renderErrorBody(
      bubble,
      {
        message: "Verify your email to use the assistant",
        action_url: "https://attacker.example/verify",
        action_label: "Send verification code",
      },
      "Request failed",
    );
    // Assert
    expect(bubble.querySelector("a")).toBeNull();
  });
});
