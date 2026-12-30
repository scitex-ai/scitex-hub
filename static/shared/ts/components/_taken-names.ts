/**
 * What to do with uploads whose names are taken.
 *
 * The server saves nothing and answers 409 `names_taken` with the names; the
 * person is asked once for all of them: Replace / Keep both / Cancel.
 */

export type OnConflict = "replace" | "keep_both";

/** The server's 409 answer. `folders`: names of folders, no choice helps. */
export interface NamesTaken {
  success: false;
  code: "names_taken";
  error: string;
  conflicts: string[];
  folders: string[];
}

const SHOWN = 8;

const TEXTS = {
  en: {
    title: (n: number) =>
      n === 1
        ? "A file already has this name"
        : "Files already have these names",
    more: (n: number) => `and ${n} more`,
    note: "Keep both saves the new file under another name, such as “S01 (2).pdf”.",
    replace: "Replace",
    keepBoth: "Keep both",
    cancel: "Cancel",
  },
  ja: {
    title: (n: number) =>
      n === 1
        ? "同じ名前のファイルがあります"
        : `同じ名前のファイルが ${n} 件あります`,
    more: (n: number) => `ほか ${n} 件`,
    note: "「両方残す」を選ぶと、新しいファイルは「S01 (2).pdf」のような別の名前で保存されます。",
    replace: "置き換える",
    keepBoth: "両方残す",
    cancel: "やめる",
  },
};

export function pageLanguage(): "ja" | "en" {
  return (document.documentElement.lang || "en").toLowerCase().startsWith("ja")
    ? "ja"
    : "en";
}

export function isNamesTaken(data: unknown): data is NamesTaken {
  return (data as NamesTaken | null)?.code === "names_taken";
}

function element<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className: string,
  text = "",
): HTMLElementTagNameMap[K] {
  const made = document.createElement(tag);
  made.className = className;
  made.textContent = text;
  return made;
}

function button(value: string, label: string, kind = ""): HTMLButtonElement {
  const made = element("button", `taken-names__button ${kind}`.trim(), label);
  made.type = "submit";
  made.value = value;
  return made;
}

/** Ask once for all names; `null` when the person cancels. */
export function askAboutTakenNames(
  names: string[],
): Promise<OnConflict | null> {
  const text = TEXTS[pageLanguage()];
  const dialog = element("dialog", "taken-names");
  const title = element("h2", "taken-names__title", text.title(names.length));
  title.id = "taken-names-title";
  dialog.setAttribute("aria-labelledby", title.id);

  const list = element("ul", "taken-names__list");
  for (const name of names.slice(0, SHOWN)) {
    list.append(element("li", "taken-names__name", name));
  }
  if (names.length > SHOWN) {
    const rest = text.more(names.length - SHOWN);
    list.append(element("li", "taken-names__more", rest));
  }

  const main = "taken-names__button--main";
  const keepBoth = button("keep_both", text.keepBoth, main);
  const form = element("form", "taken-names__buttons");
  form.method = "dialog";
  form.append(
    button("", text.cancel),
    button("replace", text.replace),
    keepBoth,
  );
  const note = element("p", "taken-names__note", text.note);
  dialog.append(title, list, note, form);
  document.body.append(dialog);

  return new Promise((resolve) => {
    dialog.addEventListener("close", () => {
      const choice = dialog.returnValue;
      dialog.remove();
      resolve(choice === "replace" || choice === "keep_both" ? choice : null);
    });
    dialog.showModal();
    keepBoth.focus();
  });
}

/**
 * Send a request, and send it again with the person's choice when names are
 * taken. Resolves to the server's answer, or `null` when the person cancels.
 */
export async function sendAsking<T>(
  send: (onConflict?: OnConflict) => Promise<T>,
): Promise<T | null> {
  const answer = await send();
  if (!isNamesTaken(answer) || answer.folders.length > 0) return answer;
  const choice = await askAboutTakenNames(answer.conflicts);
  return choice ? send(choice) : null;
}
