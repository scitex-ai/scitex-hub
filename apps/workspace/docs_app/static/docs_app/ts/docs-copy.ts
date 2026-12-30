/** Copy the current page's existing Markdown export; never the navigation UI. */
export function initDocsCopy(workspace: HTMLElement): void {
  const button = workspace.querySelector<HTMLButtonElement>("#docs-copy-page");
  if (!button) return;
  // The page wrote both in the reader's language.
  const ownLabel = button.querySelector("span")?.textContent ?? "";
  const ownTitle = button.title;
  let reset: ReturnType<typeof setTimeout> | undefined;
  button.addEventListener("click", async () => {
    const link = workspace.querySelector<HTMLAnchorElement>("#docs-download-page");
    const label = button.querySelector("span");
    if (!link || !label) return;
    if (reset) clearTimeout(reset);
    button.disabled = true;
    try {
      const response = await fetch(link.href);
      if (!response.ok) throw new Error("The documentation could not be downloaded.");
      if (!response.headers.get("content-type")?.includes("text/markdown")) throw new Error("The server did not return Markdown.");
      const text = await response.text();
      await navigator.clipboard.writeText(text);
      label.textContent = button.dataset.copied || "Copied";
    } catch (error) {
      label.textContent = button.dataset.failed || "Copy failed";
      button.title = error instanceof Error ? error.message : "Clipboard unavailable; use Download";
    } finally {
      button.disabled = false;
      reset = setTimeout(() => { label.textContent = ownLabel; button.title = ownTitle; }, 2500);
    }
  });
}
