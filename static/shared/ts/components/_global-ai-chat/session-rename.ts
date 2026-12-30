/** Rename a chat session in place: its tab title becomes an input until Enter/blur. */

export function startSessionRename(
  chip: HTMLElement,
  current: string,
  save: (title: string) => Promise<unknown>,
): void {
  const titleEl = chip.querySelector(".stx-shell-ai-session-title");
  if (!titleEl) return;

  const input = document.createElement("input");
  input.className = "stx-shell-ai-session-rename";
  input.value = current;
  titleEl.replaceWith(input);
  input.focus();
  input.select();

  const finish = async () => {
    const val = input.value.trim() || current;
    input.replaceWith(titleEl);
    titleEl.textContent = val;
    if (val !== current) await save(val);
  };

  input.addEventListener("blur", () => void finish());
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      input.blur();
    } else if (e.key === "Escape") {
      input.value = current;
      input.blur();
    }
  });
}
