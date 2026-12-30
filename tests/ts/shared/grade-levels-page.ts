/** Puts the levels of a Hub in the test page, as {% grade_levels_json %} does. */

import type { GradeLevel } from "@/utils/grade-levels";

const TEXTS = {
  fileLowest: "%(title)s: any AI may receive it",
  folderLowest: "%(title)s: everything inside is %(name)s",
  file: "%(title)s: only an AI cleared for %(name)s material receives it",
  folder: "The highest grade inside is %(name)s. What counts is the grade of each file.",
  clearance: "receives materials graded up to %(name)s",
  tagLowest: "may get %(name)s files only",
  tag: "may get files up to %(name)s",
};

/** A Hub without the setting. */
export const THREE: GradeLevel[] = [
  { id: "public", step: 1, name: "public" },
  { id: "internal", step: 4, name: "internal" },
  { id: "confidential", step: 8, name: "confidential" },
];

/** A host with its own names. */
export const FOUR: GradeLevel[] = [
  { id: "open", step: 1, name: "公開" },
  { id: "staff", step: 3, name: "職員まで" },
  { id: "board", step: 5, name: "役員まで" },
  { id: "secret", step: 8, name: "極秘" },
];

export function statePageLevels(levels: GradeLevel[], unmarked: string): void {
  document.getElementById("stx-grade-levels")?.remove();
  const script = document.createElement("script");
  script.id = "stx-grade-levels";
  script.type = "application/json";
  script.textContent = JSON.stringify({ levels, unmarked, texts: TEXTS });
  document.head.append(script);
}

export function forgetPageLevels(): void {
  document.getElementById("stx-grade-levels")?.remove();
}
