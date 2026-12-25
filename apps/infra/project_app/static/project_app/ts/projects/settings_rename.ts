/**
 * Settings > General: confirm a rename that changes the project's URL.
 *
 * The name input carries the current name/slug and the confirm texts,
 * translated by the server (data-msg-confirm-rename*, Django i18n). When the
 * new name gives another URL name, the user reads what moves (URL, Git
 * repository, folder; the old URL redirects) and confirms; the form then
 * sends rename_confirmed=1, which the server requires for a URL change
 * (settings_views._rename, services/project_rename.py).
 */

/** The URL name a project name gets: the server's slug rule, in the browser. */
export function slugFor(name: string): string {
  const ascii = name
    .normalize("NFKD")
    .replace(/[^\x00-\x7f]/g, "")
    .toLowerCase();
  let slug = ascii
    .replace(/[^\w\s-]/g, "")
    .replace(/[-\s]+/g, "-")
    .replace(/^[-_]+|[-_]+$/g, "");
  slug = slug.replace(/[^a-z0-9._-]/g, "-").replace(/^[._-]+|[._-]+$/g, "");
  return (slug || "project").slice(0, 100);
}

export function renameQuestion(input: HTMLInputElement, newName: string): string {
  const d = input.dataset;
  const fill = (text: string): string =>
    text
      .split("{name}")
      .join(newName)
      .split("{owner}")
      .join(d.renameOwner ?? "")
      .split("{slug}")
      .join(slugFor(newName))
      .split("{old}")
      .join(d.renameCurrentSlug ?? "");
  const head = fill(d.msgConfirmRename ?? "Rename this project to “{name}”?");
  const detail = fill(d.msgConfirmRenameDetail ?? "");
  return detail ? `${head}\n\n${detail}` : head;
}

/** Ask before a URL-changing rename; mark the form confirmed, or stop it. */
export function wireRenameConfirm(form: HTMLFormElement): void {
  form.addEventListener("submit", (event) => {
    const submitter = (event as SubmitEvent).submitter as HTMLButtonElement | null;
    if (submitter?.value !== "update_general") return;
    const input = form.querySelector<HTMLInputElement>("input[data-rename-current-slug]");
    const flag = form.querySelector<HTMLInputElement>("[data-rename-confirmed]");
    if (!input || !flag) return;
    const newName = input.value.trim();
    flag.value = "";
    if (slugFor(newName) === input.dataset.renameCurrentSlug) return;
    if (window.confirm(renameQuestion(input, newName))) flag.value = "1";
    else event.preventDefault();
  });
}
