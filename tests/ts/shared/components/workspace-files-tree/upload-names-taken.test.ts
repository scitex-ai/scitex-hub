/**
 * Uploads whose names are taken: the person is asked once for the whole batch,
 * before anything is sent.
 *
 * `Disk` answers requests as api/files/upload/ does (its own tests are in
 * tests/apps/project_app/views/repository/api/test_upload_names_taken.py).
 */

import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import {
  askAboutTakenNames,
  sendAsking,
} from "@/components/_taken-names";
import { FileUpload } from "@/components/workspace-files-tree/_handlers/FileUpload";
import { wireUploadForm } from "@project_app/repository/upload_files";

class Disk {
  sent: { path: string; onConflict: string | null }[] = [];
  /** Names somebody else takes between the look and the upload. */
  takenMeanwhile: string[] = [];

  constructor(
    public files: string[],
    public folders: string[] = [],
  ) {}

  private taken(conflicts: string[], folders: string[] = []): unknown {
    const error = `taken: ${conflicts.join(", ")}`;
    return { success: false, code: "names_taken", error, conflicts, folders };
  }

  answer = async (_url: string, init: { body: FormData }): Promise<unknown> => {
    const form = init.body;
    const paths = form.getAll("path") as string[];
    const folders = paths.filter((p) => this.folders.includes(p));
    let data: unknown = { success: true, path: paths[0] };
    if (folders.length) {
      data = this.taken(folders, folders);
    } else if (form.get("check_only")) {
      const conflicts = paths.filter((p) => this.files.includes(p));
      if (conflicts.length) data = this.taken(conflicts);
      this.files.push(...this.takenMeanwhile);
    } else {
      const onConflict = form.get("on_conflict") as string | null;
      if (this.files.includes(paths[0]) && !onConflict) {
        data = this.taken(paths);
      } else {
        this.sent.push({ path: paths[0], onConflict });
      }
    }
    return { json: async () => data };
  };
}

const file = (name: string): File => new File(["x"], name);
const dialog = (): HTMLDialogElement | null =>
  document.querySelector("dialog.taken-names");
const settle = (): Promise<void> => new Promise((r) => setTimeout(r, 0));

async function press(label: string): Promise<void> {
  await vi.waitFor(() => expect(dialog()).not.toBeNull());
  const button = [...dialog()!.querySelectorAll("button")].find(
    (b) => b.textContent === label,
  );
  button!.click();
  await settle();
}

function uploader(disk: Disk) {
  vi.stubGlobal("fetch", disk.answer);
  const messages: string[] = [];
  const upload = new FileUpload(
    { mode: "hub", containerId: "t", ownerUsername: "alice", projectSlug: "lab" },
    () => "csrf",
    async () => {},
    (message, type) => messages.push(`${type}: ${message}`),
  );
  return { upload, messages };
}

beforeAll(() => {
  // jsdom has <dialog> without its methods and without form method="dialog".
  const proto = HTMLDialogElement.prototype;
  proto.showModal ??= function (this: HTMLDialogElement) {
    this.open = true;
  };
  proto.close ??= function (this: HTMLDialogElement, value?: string) {
    this.open = false;
    if (value !== undefined) this.returnValue = value;
    this.dispatchEvent(new Event("close"));
  };
  document.addEventListener("submit", (event) => {
    const form = event.target as HTMLFormElement;
    if (form.getAttribute("method") !== "dialog") return;
    event.preventDefault();
    const by = event.submitter as HTMLButtonElement | null;
    form.closest("dialog")!.close(by?.value);
  });
});

beforeEach(() => {
  document.documentElement.lang = "en";
});

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("the question", () => {
  it("names the files, in Japanese, with Keep both ready for Enter", async () => {
    document.documentElement.lang = "ja";
    const answer = askAboutTakenNames(["scans/S01.pdf", "scans/S02.pdf"]);
    expect([
      dialog()!.querySelector("h2")!.textContent,
      [...dialog()!.querySelectorAll("li")].map((li) => li.textContent),
      [...dialog()!.querySelectorAll("button")].map((b) => b.textContent),
      document.activeElement!.textContent,
    ]).toEqual([
      "同じ名前のファイルが 2 件あります",
      ["scans/S01.pdf", "scans/S02.pdf"],
      ["やめる", "置き換える", "両方残す"],
      "両方残す",
    ]);
    await press("両方残す");
    expect(await answer).toBe("keep_both");
  });

  it("shows a name as text, never as HTML", async () => {
    const answer = askAboutTakenNames(["<img src=x>.pdf"]);
    expect(dialog()!.querySelector("img")).toBeNull();
    await press("Cancel");
    expect(await answer).toBeNull();
  });

  it("counts the names it does not show", async () => {
    void askAboutTakenNames(Array.from({ length: 20 }, (_, i) => `${i}.pdf`));
    expect(dialog()!.querySelector("li:last-child")!.textContent).toBe(
      "and 12 more",
    );
    await press("Cancel");
  });

  it("takes Escape as Cancel", async () => {
    const answer = askAboutTakenNames(["a.pdf"]);
    dialog()!.close();
    expect(await answer).toBeNull();
  });
});

describe("uploading a batch", () => {
  it("does not ask when all names are free", async () => {
    const disk = new Disk([]);
    const { upload, messages } = uploader(disk);
    const saved = await upload.uploadFiles([file("a.pdf")], "scans");
    expect([saved, disk.sent, messages.at(-1)]).toEqual([
      true,
      [{ path: "scans/a.pdf", onConflict: null }],
      "success: Added 1 file to scans/",
    ]);
  });

  it("asks once and sends the choice only for the taken names", async () => {
    const disk = new Disk(["S01.pdf", "S02.pdf"]);
    const { upload } = uploader(disk);
    const batch = ["S01.pdf", "S02.pdf", "S03.pdf"].map(file);
    const done = upload.uploadFiles(batch, "");
    await press("Replace");
    expect([await done, disk.sent]).toEqual([
      true,
      [
        { path: "S01.pdf", onConflict: "replace" },
        { path: "S02.pdf", onConflict: "replace" },
        { path: "S03.pdf", onConflict: null },
      ],
    ]);
  });

  it("sends nothing at all when the person cancels", async () => {
    const disk = new Disk(["S01.pdf"]);
    const { upload, messages } = uploader(disk);
    const done = upload.uploadFiles([file("S01.pdf"), file("S02.pdf")], "");
    await press("Cancel");
    expect([await done, disk.sent, messages.at(-1)]).toEqual([
      false,
      [],
      "info: Nothing was uploaded",
    ]);
  });

  it("asks again for a name that was taken meanwhile", async () => {
    const disk = new Disk([]);
    disk.takenMeanwhile = ["b.pdf"];
    const { upload } = uploader(disk);
    const done = upload.uploadFiles([file("a.pdf"), file("b.pdf")], "");
    await press("Keep both");
    expect([await done, disk.sent]).toEqual([
      true,
      [
        { path: "a.pdf", onConflict: null },
        { path: "b.pdf", onConflict: "keep_both" },
      ],
    ]);
  });

  it("does not let two files of one batch replace each other", async () => {
    const disk = new Disk(["a.pdf"]);
    const { upload } = uploader(disk);
    const done = upload.uploadFiles([file("a.pdf"), file("a.pdf")], "");
    await press("Replace");
    await done;
    expect(disk.sent.map((s) => s.onConflict)).toEqual(["replace", "keep_both"]);
  });

  it("says so, without a question, when a folder has the name", async () => {
    const disk = new Disk([], ["data"]);
    const { upload, messages } = uploader(disk);
    const saved = await upload.uploadFiles([file("data")], "");
    expect([saved, dialog(), messages.at(-1)]).toEqual([
      false,
      null,
      "error: 1 file was not saved: taken: data",
    ]);
  });
});

describe("one request that may be refused", () => {
  it("is sent again with the choice", async () => {
    const choices: (string | undefined)[] = [];
    const done = sendAsking(async (onConflict) => {
      choices.push(onConflict);
      return onConflict
        ? { success: true }
        : { code: "names_taken", conflicts: ["refs.bib"], folders: [] };
    });
    await press("Keep both");
    expect([await done, choices]).toEqual([
      { success: true },
      [undefined, "keep_both"],
    ]);
  });
});

describe("the Upload files page", () => {
  it("opens the folder after the upload", async () => {
    const disk = new Disk(["図 1/S01.pdf"]);
    vi.stubGlobal("fetch", disk.answer);
    document.body.innerHTML = `
      <form data-upload-form data-owner="alice" data-slug="lab">
        <input name="csrfmiddlewaretoken" value="t">
        <input id="directory" value="/図 1/">
        <div data-upload-status hidden></div>
        <input type="file" id="files">
        <button type="submit">Upload</button>
      </form>`;
    const form = document.querySelector("form")!;
    Object.defineProperty(form.querySelector("#files"), "files", {
      value: [file("S01.pdf")],
    });
    const opened: string[] = [];
    wireUploadForm(form, (url) => opened.push(url));
    form.querySelector("button")!.click();
    await press("Keep both");
    await vi.waitFor(() => expect(opened).toHaveLength(1));
    expect([opened[0], disk.sent[0].onConflict]).toEqual([
      `/alice/lab/${encodeURIComponent("図 1")}/`,
      "keep_both",
    ]);
  });
});
