/**
 * The AI panel's console terminal connects (and so starts the user's billed
 * computing environment) only once the panel is shown -- not on page load
 * with the panel collapsed.
 */
import { describe, expect, it } from "vitest";

import { whenPanelShown } from "../../static/shared/ts/components/_global-ai-chat/panel-visibility";

function panel(collapsed: boolean): HTMLElement {
  const el = document.createElement("aside");
  if (collapsed) el.classList.add("collapsed");
  document.body.appendChild(el);
  return el;
}

const settle = () => new Promise((r) => setTimeout(r, 0));

describe("whenPanelShown", () => {
  it("does not open the console while the panel is collapsed", async () => {
    // Arrange
    const el = panel(true);
    let opened = 0;
    // Act
    whenPanelShown(el, () => (opened += 1));
    await settle();
    // Assert
    expect(opened).toBe(0);
  });

  it("opens the console once the panel is shown", async () => {
    // Arrange
    const el = panel(true);
    let opened = 0;
    whenPanelShown(el, () => (opened += 1));
    // Act
    el.classList.remove("collapsed");
    await settle();
    // Assert
    expect(opened).toBe(1);
  });

  it("opens the console only once however often the panel is toggled", async () => {
    // Arrange
    const el = panel(true);
    let opened = 0;
    whenPanelShown(el, () => (opened += 1));
    // Act
    el.classList.remove("collapsed");
    await settle();
    el.classList.add("collapsed");
    await settle();
    el.classList.remove("collapsed");
    await settle();
    // Assert
    expect(opened).toBe(1);
  });

  it("opens the console at once when the panel is already shown", () => {
    // Arrange
    const el = panel(false);
    let opened = 0;
    // Act
    whenPanelShown(el, () => (opened += 1));
    // Assert
    expect(opened).toBe(1);
  });
});
