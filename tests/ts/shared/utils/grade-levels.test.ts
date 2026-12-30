/**
 * A host names the levels of its material grades itself: the file tree and the
 * chat pane follow what the page states, whatever the number of levels.
 */

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { isWithheld } from "@/components/_global-ai-chat/change-note";
import { rowLabel } from "@/components/_global-ai-chat/model-badge";
import { gradeBadge, gradeOfAction } from "@/components/workspace-files-tree/_FileGrade";
import { buildGradeSubmenu } from "@/components/workspace-files-tree/_handlers/ContextMenuItems";
import { FOUR, forgetPageLevels, statePageLevels } from "../grade-levels-page";

/** The pane's list of AIs, each with its clearance. */
function offer(clearances: Record<string, string>): void {
  const select = document.createElement("select");
  select.setAttribute("data-ai-destination-select", "");
  for (const [id, clearance] of Object.entries(clearances)) {
    const option = document.createElement("option");
    option.value = id;
    option.dataset.clearance = clearance;
    select.append(option);
  }
  document.body.append(select);
}

const said = (destination_id: string, clearance: string) =>
  [{ role: "user", text: "q", destination_id, clearance }] as Parameters<typeof isWithheld>[0];

beforeEach(() => statePageLevels(FOUR, "staff"));

afterEach(() => {
  forgetPageLevels();
  document.body.innerHTML = "";
});

describe("a host with four levels of its own", () => {
  it("offers its names in the file menu, lowest first, each with an icon", () => {
    // Arrange
    const selected = 1;

    // Act
    const items = buildGradeSubmenu(selected).map((i) => [i.label, i.icon, i.action]);

    // Assert
    expect(items).toEqual([
      ["公開", "fa-globe", "grade-open"],
      ["職員まで", "fa-building", "grade-staff"],
      ["役員まで", "fa-building", "grade-board"],
      ["極秘", "fa-lock", "grade-secret"],
    ]);
  });

  it("takes only its own levels from a menu action", () => {
    // Arrange
    const actions = ["grade-board", "grade-confidential"];

    // Act
    const grades = actions.map(gradeOfAction);

    // Assert
    expect(grades).toEqual(["board", null]);
  });

  it("marks every level but that of an ungraded file", () => {
    // Arrange
    const ids = FOUR.map((level) => level.id);

    // Act
    const marked = ids.filter((id) => gradeBadge(id, false) !== "");

    // Assert
    expect(marked).toEqual(["open", "board", "secret"]);
  });

  it("shows a grade it does not know as the highest", () => {
    // Arrange
    const grade = "confidential";

    // Act
    const badge = gradeBadge(grade, false);

    // Assert
    expect([badge.includes("wft-grade-highest"), badge.includes("fa-lock")]).toEqual([true, true]);
  });

  it("writes a name with a quote or a tag as text into the badge", () => {
    // Arrange
    statePageLevels([{ id: "open", step: 1, name: '<b>"all"' }, FOUR[3]], "secret");

    // Act
    // (the menu writes its labels as text: file-grade.test.ts)
    const html = gradeBadge("open", false);

    // Assert
    expect(html.includes("<b>")).toBe(false);
  });

  it("shows an AI's clearance by the host's name", () => {
    // Arrange
    const row = { id: "a", provider: "P", model: "m", api_base: "", label: "Ours", clearance: "board" };

    // Act
    const label = rowLabel(row);

    // Assert
    expect(label).toBe("Ours (may get files up to 役員まで)");
  });

  it.each([
    ["staff after board", "staff", "board", true],
    ["board after staff", "board", "staff", false],
    ["a message with an old level", "board", "confidential", true],
    ["an AI with an unknown clearance", "internal", "staff", true],
  ])("says what is withheld: %s", (_case, now, then, withheld) => {
    // Arrange
    offer({ now, before: "open" });

    // Act
    const verdict = isWithheld(said("before", then), "now");

    // Assert
    expect(verdict).toBe(withheld);
  });
});

describe("a page that states no levels", () => {
  beforeEach(forgetPageLevels);

  it("offers none", () => {
    // Arrange
    const selected = 1;

    // Act
    const items = buildGradeSubmenu(selected);

    // Assert
    expect(items).toEqual([]);
  });

  it("counts everything said to another AI as withheld", () => {
    // Arrange
    offer({ now: "confidential", before: "public" });

    // Act
    const verdict = isWithheld(said("before", "public"), "now");

    // Assert
    expect(verdict).toBe(true);
  });
});

describe("an AI for which the page states no clearance (a user's own key)", () => {
  it("is not said to miss anything: the server withholds nothing there", () => {
    // Arrange
    offer({ now: "" });

    // Act
    const verdict = isWithheld(said("before", ""), "now");

    // Assert
    expect(verdict).toBe(false);
  });
});
