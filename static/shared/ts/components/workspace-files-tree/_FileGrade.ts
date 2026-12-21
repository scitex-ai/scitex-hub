/**
 * Workspace Files Tree - material grades
 *
 * The context menu's "Grade" submenu sets which AI may receive a file or
 * folder (public < internal < confidential) through the Hub operation
 * hub.files.grade, the same one agents call over REST, MCP and scitex-hub.
 * The server writes the project's .scitex/grades.yaml; for a folder, the
 * grade covers everything inside it.
 */

import { getCsrfToken } from "../../utils/csrf";

export const GRADES = ["public", "internal", "confidential"] as const;
export type Grade = (typeof GRADES)[number];

/** The menu action for a grade, e.g. "grade-confidential". */
export const GRADE_ACTION_PREFIX = "grade-";

export function gradeOfAction(action: string): Grade | null {
  if (!action.startsWith(GRADE_ACTION_PREFIX)) return null;
  const grade = action.slice(GRADE_ACTION_PREFIX.length);
  return (GRADES as readonly string[]).includes(grade) ? (grade as Grade) : null;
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
  grade: Grade,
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

const BADGES: Record<string, { icon: string; file: string; folder: string }> = {
  public: {
    icon: "fa-globe",
    file: "Public: any AI may receive it",
    folder: "Public: everything inside is public",
  },
  confidential: {
    icon: "fa-lock",
    file: "Confidential: only an AI cleared for confidential material receives it",
    folder: "Holds confidential material",
  },
};

/**
 * The row badge for a grade. Internal, the default, has none, so most rows
 * stay plain and a badge always means someone chose it.
 */
export function gradeBadge(grade: string | undefined, folder: boolean): string {
  const badge = grade ? BADGES[grade] : undefined;
  if (!badge) return "";
  const title = folder ? badge.folder : badge.file;
  return (
    `<span class="wft-grade wft-grade-${grade}" data-grade="${grade}" ` +
    `title="${title}" aria-label="${title}">` +
    `<i class="fas ${badge.icon}" aria-hidden="true"></i></span>`
  );
}
