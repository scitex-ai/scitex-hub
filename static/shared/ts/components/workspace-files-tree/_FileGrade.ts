/**
 * Workspace Files Tree - material grades
 *
 * The context menu's "Grade" submenu sets which AI may receive a file or
 * folder, by the levels this Hub uses, through the Hub operation
 * hub.files.grade, the same one agents call over REST, MCP and scitex-hub.
 * The server writes the project's .scitex/grades.yaml; for a folder, the
 * grade covers everything inside it.
 */

import { getCsrfToken } from "../../utils/csrf";
import { escapeHtml } from "../../utils/escape-html";
import {
  gradeLevels,
  levelIcon,
  levelText,
  materialStep,
  unmarkedLevel,
} from "../../utils/grade-levels";

/** The menu action for a grade, e.g. "grade-confidential". */
export const GRADE_ACTION_PREFIX = "grade-";

export function gradeOfAction(action: string): string | null {
  if (!action.startsWith(GRADE_ACTION_PREFIX)) return null;
  const grade = action.slice(GRADE_ACTION_PREFIX.length);
  return gradeLevels().some((level) => level.id === grade) ? grade : null;
}

/** hub.files ids write a path's "/" as "~". */
export function fileId(path: string): string {
  return path.replace(/^\/+|\/+$/g, "").replace(/\//g, "~");
}

export function gradeUrl(path: string): string {
  return `/api/v1/hub/files/${encodeURIComponent(fileId(path))}/grade`;
}

export interface GradeAnswer {
  ok: boolean;
  grade: string;
  detail: string;
}

/** Call hub.files.grade for one path of project "owner/slug". */
export async function callGrade(
  project: string,
  path: string,
  grade: string,
): Promise<GradeAnswer> {
  const response = await fetch(gradeUrl(path), {
    method: "POST",
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": getCsrfToken(),
      "Idempotency-Key": crypto.randomUUID(),
    },
    body: JSON.stringify({ project, grade }),
  });
  let payload: Record<string, any> = {};
  try {
    payload = await response.json();
  } catch {
    /* an empty or non-JSON answer: reported by status below */
  }
  return {
    ok: response.ok,
    grade: String(payload.data?.grade ?? ""),
    detail: String(payload.detail ?? payload.title ?? response.statusText),
  };
}

/**
 * The row badge for a grade. The level of a material nobody graded has none,
 * so most rows stay plain and a badge always means someone chose it. A grade
 * the page does not know is shown as the highest, which is how it counts.
 */
export function gradeBadge(grade: string | undefined, folder: boolean): string {
  const levels = gradeLevels();
  if (!grade || !levels.length || grade === unmarkedLevel()) return "";
  const step = materialStep(grade);
  const lowest = step === levels[0].step;
  const role = lowest ? " wft-grade-lowest" : step === materialStep(undefined) ? " wft-grade-highest" : "";
  const kind = folder ? "folder" : "file";
  const title = escapeHtml(levelText(lowest ? `${kind}Lowest` : kind, grade));
  const id = escapeHtml(grade);
  return (
    `<span class="wft-grade wft-grade-${id}${role}" data-grade="${id}" ` +
    `title="${title}" aria-label="${title}">` +
    `<i class="fas ${levelIcon(grade)}" aria-hidden="true"></i></span>`
  );
}
