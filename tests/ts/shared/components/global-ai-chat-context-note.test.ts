/**
 * When earlier messages are not sent (another AI model or project), the pane
 * shows a neutral line in the page's language (from the server's catalogue).
 */

import { describe, expect, it } from "vitest";

import { contextChangedText } from "@/components/_global-ai-chat/chat-mode";

describe("the new-conversation note", () => {
  it("uses the page's translated sentence", () => {
    // Arrange
    const doc = new DOMParser().parseFromString(
      '<body><span hidden data-ai-context-changed>AI モデルまたはプロジェクトが変わったため、ここから新しい会話です</span></body>',
      "text/html",
    );

    // Act
    const text = contextChangedText(doc);

    // Assert
    expect(text).toBe("AI モデルまたはプロジェクトが変わったため、ここから新しい会話です");
  });

  it("falls back to English when the page has no sentence", () => {
    // Arrange
    const doc = new DOMParser().parseFromString("<body></body>", "text/html");

    // Act
    const text = contextChangedText(doc);

    // Assert
    expect(text).toBe("The AI model or project changed, so a new conversation starts here.");
  });
});
