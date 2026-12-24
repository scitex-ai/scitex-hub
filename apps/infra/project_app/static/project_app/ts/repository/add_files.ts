/**
 * Add files on the repository screen: from its "Add file" menu, or by dropping
 * files and folders anywhere on the list. They go into the folder that is open,
 * and the list is loaded again. Without this script the menu leads to the
 * "Upload files" page.
 *
 * Markup: [data-add-files] in repository/browse_partials/browse_tabs.html and
 * my_projects_app/partials/hub_tabs.html (the project's first page); it is there
 * only for somebody who may change the project.
 */

import { FileUpload } from "@/components/workspace-files-tree/_handlers/FileUpload";
import { showTreeMessage } from "@/components/workspace-files-tree/_handlers/TreeMessageHandler";
import { getCsrfToken } from "@/utils/csrf";

const DROPPING = "files-dropping";

export function wireAddFiles(
  menu: HTMLElement,
  list: HTMLElement,
  reload: () => void = () => window.location.reload(),
): void {
  const { owner = "", slug = "", folder = "" } = menu.dataset;
  const uploader = new FileUpload(
    { mode: "hub", containerId: "", ownerUsername: owner, projectSlug: slug },
    getCsrfToken,
    async () => {},
    showTreeMessage,
  );
  const then = async (added: Promise<boolean>): Promise<void> => {
    if (await added) reload();
  };

  menu.querySelectorAll<HTMLElement>("[data-add]").forEach((item) => {
    item.hidden = false;
    item.addEventListener("click", (event) => {
      event.preventDefault();
      void then(uploader.addFiles(folder, item.dataset.add === "folder"));
    });
  });

  const brings = (event: DragEvent): boolean =>
    event.dataTransfer?.types.includes("Files") ?? false;
  list.addEventListener("dragover", (event) => {
    if (!brings(event)) return;
    event.preventDefault();
    list.classList.add(DROPPING);
  });
  list.addEventListener("dragleave", (event) => {
    if (!list.contains(event.relatedTarget as Node | null))
      list.classList.remove(DROPPING);
  });
  list.addEventListener("drop", (event) => {
    if (!brings(event) || !event.dataTransfer) return;
    event.preventDefault();
    list.classList.remove(DROPPING);
    void then(uploader.uploadDrop(event.dataTransfer, folder));
  });
}

const menu = document.querySelector<HTMLElement>("[data-add-files]");
const list = document.querySelector<HTMLElement>(
  ".browse-container, .hub-browse-container",
);
if (menu && list) wireAddFiles(menu, list);
