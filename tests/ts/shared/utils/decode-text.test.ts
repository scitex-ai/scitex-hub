import { describe, expect, it } from "vitest";

import { decodeText, noteEncoding } from "@/utils/decode-text";

const bytes = (hex: string) =>
  new Uint8Array(hex.match(/../g)!.map((pair) => parseInt(pair, 16)));

describe("a file's text in its own encoding", () => {
  it.each([
    ["UTF-8", "e5b9b4e9bda22c31", "年齢,1"],
    ["Shift_JIS", "944e97ee2c31", "年齢,1"],
    ["Shift_JIS", "82a082a2b1b2", "あいｱｲ"],
    ["EUC-JP", "c7afcef0a4a22c31", "年齢あ,1"],
    ["EUC-JP", "a4a2a4a4a4a6", "あいう"],
  ])("%s %s", (encoding, hex, text) => {
    // Arrange
    const file = bytes(hex);
    // Act
    const decoded = decodeText(file);
    // Assert
    expect(decoded).toEqual({ text, encoding });
  });

  it.each([
    ["5 µm", "3520b56d"],
    ["±0.5 °C", "b1302e3520b043"],
    ["Schrödinger", "53636872f664696e676572"],
    ["née", "6ee965"],
    ["résumé, naïve café", "72e973756de92c206e61ef766520636166e9"],
  ])("does not take European text for Japanese: %s", (_text, hex) => {
    // Arrange
    const file = bytes(hex);
    // Act
    const { encoding } = decodeText(file);
    // Assert
    expect(encoding).toBeNull();
  });
});

describe("the note over a file", () => {
  it("names an encoding other than UTF-8, once", () => {
    // Arrange
    const host = document.createElement("div");
    // Act
    noteEncoding(host, "EUC-JP");
    noteEncoding(host, "Shift_JIS");
    // Assert
    expect(host.textContent).toBe("Shift_JIS");
  });

  it("is gone for a UTF-8 file", () => {
    // Arrange
    const host = document.createElement("div");
    noteEncoding(host, "Shift_JIS");
    // Act
    noteEncoding(host, "UTF-8");
    // Assert
    expect(host.childElementCount).toBe(0);
  });
});
