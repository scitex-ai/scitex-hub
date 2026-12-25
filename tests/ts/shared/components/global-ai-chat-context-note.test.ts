/**
 * When earlier messages are not sent (another AI model or project), the pane
 * shows a neutral line in the page's language (from the server's catalogue).
 */

import { describe, expect, it } from "vitest";

import {
  contextChangedText,
  modelSwitchedText,
} from "@/components/_global-ai-chat/chat-mode";

describe("the new-conversation note", () => {
  it("uses the page's translated sentence", () => {
    // Arrange
    const doc = new DOMParser().parseFromString(
      '<body><span hidden data-ai-context-changed>プロジェクトが変わったため、ここから新しい会話です</span></body>',
      "text/html",
    );

    // Act
    const text = contextChangedText(doc);

    // Assert
    expect(text).toBe("プロジェクトが変わったため、ここから新しい会話です");
  });

  it("falls back to English when the page has no sentence", () => {
    // Arrange
    const doc = new DOMParser().parseFromString("<body></body>", "text/html");

    // Act
    const text = contextChangedText(doc);

    // Assert
    expect(text).toBe("The project changed, so a new conversation starts here.");
  });
});

describe("the model-switch note", () => {
  it("names the selected model in the page's language", () => {
    // Arrange
    const doc = new DOMParser().parseFromString(
      '<body><select data-ai-destination-select><option value="d-groq">GPT-OSS 120B · Groq</option>' +
        '<option value="d-tsubame">Qwen4 · TSUBAME</option></select>' +
        '<span hidden data-ai-model-switched>AI モデルを %(label)s に切り替えました（会話は続いています）</span></body>',
      "text/html",
    );

    // Act
    const text = modelSwitchedText("d-tsubame", doc);

    // Assert
    expect(text).toBe("AI モデルを Qwen4 · TSUBAME に切り替えました（会話は続いています）");
  });
});
