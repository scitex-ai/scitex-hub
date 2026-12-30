/**
 * The files a person chose or dropped, folders included.
 *
 * A file of a chosen folder keeps its place in it ("paper/figures/a.png"):
 * browsers state it as `webkitRelativePath` for a file input, and through
 * `webkitGetAsEntry` for a drop; dropped files get theirs noted here.
 */

const places = new WeakMap<File, string>();

/** What the system puts into folders by itself. */
const SYSTEM_FILES = new Set([".DS_Store", "Thumbs.db", "desktop.ini"]);
/** A repository's own records: the project has its own. */
const REPOSITORY_FOLDERS = new Set([".git", ".hg", ".svn"]);

/** Where *file* goes inside the folder it is added to. */
export function placeOf(file: File): string {
  return places.get(file) || file.webkitRelativePath || file.name;
}

/** *files* without what nobody means to bring along. */
export function meant(files: Iterable<File> | ArrayLike<File>): File[] {
  return Array.from(files).filter((file) => {
    const parts = placeOf(file).split("/");
    const name = parts.pop() ?? "";
    return (
      !(parts.length > 0 && SYSTEM_FILES.has(name)) &&
      !parts.some((part) => REPOSITORY_FOLDERS.has(part))
    );
  });
}

/** Open the browser's own window to choose files, or one folder. */
export function chooseFiles(wholeFolder = false): Promise<File[]> {
  const input = document.createElement("input");
  input.type = "file";
  input.multiple = true;
  input.webkitdirectory = wholeFolder;
  input.hidden = true;
  // On the page while the window is open: Safari drops the choice otherwise.
  document.body.append(input);
  return new Promise((resolve) => {
    const done = (): void => {
      input.remove();
      resolve(Array.from(input.files ?? []));
    };
    input.addEventListener("change", done, { once: true });
    input.addEventListener("cancel", done, { once: true });
    input.click();
  });
}

function fileOf(entry: FileSystemFileEntry): Promise<File> {
  return new Promise((resolve, reject) => entry.file(resolve, reject));
}

/** `readEntries` gives at most 100 at a time, and none at the end. */
async function entriesOf(
  folder: FileSystemDirectoryEntry,
): Promise<FileSystemEntry[]> {
  const reader = folder.createReader();
  const all: FileSystemEntry[] = [];
  for (;;) {
    const some = await new Promise<FileSystemEntry[]>((resolve, reject) =>
      reader.readEntries(resolve, reject),
    );
    if (!some.length) return all;
    all.push(...some);
  }
}

async function walk(entry: FileSystemEntry, above: string): Promise<File[]> {
  const place = above ? `${above}/${entry.name}` : entry.name;
  if (entry.isFile) {
    const file = await fileOf(entry as FileSystemFileEntry);
    places.set(file, place);
    return [file];
  }
  if (REPOSITORY_FOLDERS.has(entry.name)) return [];
  const files: File[] = [];
  for (const child of await entriesOf(entry as FileSystemDirectoryEntry)) {
    files.push(...(await walk(child, place)));
  }
  return files;
}

/**
 * The files of a drop. Call it inside the drop event: the browser empties
 * `data` as soon as the event is over, so everything is taken out first.
 */
export function filesOfDrop(data: DataTransfer): Promise<File[]> {
  const plain = Array.from(data.files);
  const entries = Array.from(data.items ?? [])
    .filter((item) => item.kind === "file")
    .map((item) => item.webkitGetAsEntry?.() ?? null);
  if (!entries.some((entry) => entry?.isDirectory)) {
    return Promise.resolve(plain);
  }
  return Promise.all(
    entries.map((entry) => (entry ? walk(entry, "") : [])),
  ).then((found) => found.flat());
}
