import { afterEach, describe, expect, it } from "vitest";
import { readActiveProjectSlug } from "../../../../static/shared/ts/components/_global-ai-chat/context";

/** The chat's own page works with the project it names above the question. */
describe("the project a question is about", () => {
  afterEach(() => {
    delete document.body.dataset.activeProjectKey;
    window.history.replaceState(null, "", "/");
  });

  it("is the one the page is about when the address names none", () => {
    // Arrange
    document.body.dataset.activeProjectKey = "ann/leaves";
    // Act
    const project = readActiveProjectSlug();
    // Assert
    expect(project).toBe("ann/leaves");
  });

  it("is the one of the address when it names one", () => {
    // Arrange
    document.body.dataset.activeProjectKey = "ann/leaves";
    window.history.replaceState(null, "", "/chat/?project=ann/roots");
    // Act
    const project = readActiveProjectSlug();
    // Assert
    expect(project).toBe("ann/roots");
  });
});
