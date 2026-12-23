/**
 * The "Upload files" page: sends the files one by one, asks once when names
 * are taken, then opens the folder. Without this script the form is sent as a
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

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!files.files?.length) return;
    const path = folder.value.trim().replace(/^\/+|\/+$/g, "");
    submit.disabled = true;
    const saved = await uploader.uploadFiles(files.files, path);
    submit.disabled = false;
    if (!saved) return;
    const parts = [owner, slug, ...path.split("/").filter(Boolean)];
    open(`/${parts.map(encodeURIComponent).join("/")}/`);
  });
}

const form = document.querySelector<HTMLFormElement>("form[data-upload-form]");
if (form) wireUploadForm(form);
