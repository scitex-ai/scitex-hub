/** The address of a project file's content; any file name is allowed. */
export function fileUrl(
  filePath: string,
  projectId: string,
  options: Record<string, string> = {},
): string {
  const path = filePath.split("/").map(encodeURIComponent).join("/");
  const query = new URLSearchParams({ project_id: projectId, ...options });
  return `/api/workspace/file-content/${path}?${query}`;
}
