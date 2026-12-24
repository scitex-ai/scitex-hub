/**
 * The "Upload files" page: sends the files one by one, asks once when names
 * are taken, then opens the folder. A whole folder can be chosen, and files and
 * folders can be dropped on the page. Without this script the form is sent as a
 * whole, and the page that comes back asks.
 */

import { FileUpload } from "@/components/workspace-files-tree/_handlers/FileUpload";
import { getCsrfToken } from "@/utils/csrf";

export function wireUploadForm(
  form: HTMLFormElement,
  open: (url: string) => void = (url) => window.location.assign(url),
): void {
  const { owner = "", slug = "" } = form.dataset;
  const files = form.querySelector<HTMLInputElement>("#files");
  const folder = form.querySelector<HTMLInputElement>("#directory");
  const status = form.querySelector<HTMLElement>("[data-upload-status]");
  const submit = form.querySelector<HTMLButtonElement>("[type=submit]");
  if (!files || !folder || !status || !submit) return;

  const uploader = new FileUpload(
    { mode: "hub", containerId: "", ownerUsername: owner, projectSlug: slug },
    getCsrfToken,
    async () => {},
    (message, type) => {
      status.hidden = false;
      status.className = `alert alert-${type === "error" ? "danger" : "info"}`;
      status.textContent = message;
    },
  );

  const add = async (
    how: (path: string) => Promise<boolean>,
  ): Promise<void> => {
    const path = folder.value.trim().replace(/^\/+|\/+$/g, "");
    submit.disabled = true;
    const saved = await how(path);
    submit.disabled = false;
    if (!saved) return;
    const parts = [owner, slug, ...path.split("/").filter(Boolean)];
    open(`/${parts.map(encodeURIComponent).join("/")}/`);
  };

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const chosen = files.files;
    if (chosen?.length) void add((path) => uploader.uploadFiles(chosen, path));
  });

  const more = form.querySelector<HTMLElement>("[data-upload-more]");
  if (!more) return;
  more.hidden = false;
  more
    .querySelector("[data-upload-folder]")
    ?.addEventListener(
      "click",
      () => void add((path) => uploader.addFiles(path, true)),
    );
  document.addEventListener("dragover", (event) => {
    if (event.dataTransfer?.types.includes("Files")) event.preventDefault();
  });
  document.addEventListener("drop", (event) => {
    const data = event.dataTransfer;
    if (!data?.types.includes("Files")) return;
    event.preventDefault();
    void add((path) => uploader.uploadDrop(data, path));
  });
}

const form = document.querySelector<HTMLFormElement>("form[data-upload-form]");
if (form) wireUploadForm(form);
