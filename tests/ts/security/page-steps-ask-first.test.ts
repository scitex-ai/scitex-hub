/** A step that presses or fills something asks the person first; one that only shows something does not. */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { UIActionArgs, UIStep } from "@/components/ui-action/index";
import { askPerson, YES_AFTER_MS } from "@/components/ui-action/question";
import { appendConfirmButton } from "@/components/_global-ai-chat/message-actions";

type Run = (args: UIActionArgs, sender: "ai" | "workspace") => Promise<boolean>;
let runUIActions: Run;
let pressed: string[];

const wait = (ms = 0) => new Promise((resolve) => setTimeout(resolve, ms));
const question = () => document.querySelector("stx-step-question")?.shadowRoot ?? null;
const text = () => question()?.querySelector("dialog")?.textContent ?? "";
const start = (...steps: UIStep[]) => runUIActions({ steps, delay_ms: 0 }, "ai");

async function answer(which: "yes" | "no"): Promise<void> {
  if (which === "yes") await wait(YES_AFTER_MS + 50);
  question()!.querySelectorAll("button")[which === "yes" ? 0 : 1].click();
}

function show(html: string): void {
  document.documentElement.replaceChild(document.createElement("body"), document.body);
  document.body.innerHTML = html;
  document.body.addEventListener("click", (event) => pressed.push((event.target as Element).id));
}

beforeAll(() => {
  // jsdom has the dialog element without its methods.
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.open = true;
  };
  Element.prototype.scrollIntoView ??= () => undefined;
});

beforeEach(async () => {
  pressed = [];
  // Each test is a page of its own: the count of refusals starts again.
  vi.resetModules();
  ({ runUIActions } = await import("@/components/ui-action/index"));
});

afterEach(async () => {
  while (question()) {
    await answer("no");
    await wait();
  }
});

const DELETE = `<section><h2>Danger zone</h2><button id="del"><i id="icon"></i>Delete project</button></section>`;
const TITLE = `<form><label for="t">Title</label><input id="t" value="old"><button id="save" type="button">Save</button></form>`;

describe("a click", () => {
  it("names the button and its place, and waits", async () => {
    show(DELETE);
    void start({ action: "click", selector: "#del" });
    await wait();
    expect([text().includes("Delete project"), text().includes("Danger zone"), pressed]).toEqual([true, true, []]);
  });

  it("is done once after a yes", async () => {
    show(DELETE);
    const run = start({ action: "click", selector: "#icon" });
    await wait();
    await answer("yes");
    expect([await run, pressed, question()]).toEqual([true, ["del"], null]);
  });

  it("is not done after a no, nor are the steps after it", async () => {
    show(DELETE + TITLE);
    const run = start({ action: "click", selector: "#del" }, { action: "click", selector: "#save" });
    await wait();
    await answer("no");
    expect([await run, pressed, question()]).toEqual([false, [], null]);
  });

  it("asks again for the next one", async () => {
    show(DELETE + TITLE);
    void start({ action: "click", selector: "#del" }, { action: "click", selector: "#save" });
    await wait();
    await answer("yes");
    await wait(30);
    expect([pressed, text().includes("Save")]).toEqual([["del"], true]);
  });

  it("cannot be agreed to in the first moment", async () => {
    show(DELETE);
    void start({ action: "click", selector: "#del" });
    await wait();
    question()!.querySelectorAll("button")[0].click();
    await wait();
    expect([pressed, question() !== null]).toEqual([[], true]);
  });

  it("is not done when the button became another one meanwhile", async () => {
    show(DELETE);
    const run = start({ action: "click", selector: "#del" });
    await wait();
    document.getElementById("del")!.textContent = "Delete account";
    await answer("yes");
    expect([await run, pressed]).toEqual([false, []]);
  });

  it("shows where a link leads", async () => {
    show(`<a id="l" href="https://example.com/x?y=1">Docs</a>`);
    void start({ action: "click", selector: "#l" });
    await wait();
    expect(text()).toContain("https://example.com/x?y=1");
  });
});

describe("no answer", () => {
  const wish = () => ({
    kind: "press" as const, element: document.body, name: "Save", place: "", address: "", value: "",
    run: () => undefined,
  });

  it("is a no after the time", async () => {
    const agreed = await askPerson(wish(), "ai", 30);
    expect([agreed, question()]).toEqual([false, null]);
  });

  it("is a no when the page is left", async () => {
    const asked = askPerson(wish(), "workspace");
    window.dispatchEvent(new Event("pagehide"));
    expect([await asked, question()]).toEqual([false, null]);
  });

  it("is a no when the dialog is closed", async () => {
    const asked = askPerson(wish(), "ai");
    question()!.querySelector("dialog")!.dispatchEvent(new Event("close"));
    expect(await asked).toBe(false);
  });

  it("three times in a row ends the questions of this page", async () => {
    show(DELETE);
    for (let i = 0; i < 3; i += 1) {
      const run = start({ action: "click", selector: "#del" });
      await wait();
      await answer("no");
      await run;
    }
    expect([await start({ action: "click", selector: "#del" }), question()]).toEqual([false, null]);
  });
});

describe("the question itself", () => {
  const SELECTORS = [
    "stx-step-question", "stx-step-question button", "stx-step-question *", "dialog", "dialog button",
    "[data-person-only]", "[data-person-only] button", "body > :last-child", "button:not([id])",
  ];

  it("is out of reach of every selector of the page", async () => {
    show(DELETE);
    void start({ action: "click", selector: "#del" });
    await wait();
    const inside = [...question()!.querySelectorAll("*")];
    const reached = [...document.querySelectorAll("*")].filter((el) => inside.includes(el));
    expect([inside.length > 5, reached]).toEqual([true, []]);
  });

  it.each(SELECTORS)("is not answered by a step on %s", async (selector) => {
    show(DELETE);
    void start({ action: "click", selector: "#del" });
    await wait(YES_AFTER_MS + 50);
    const asked = question();
    void start({ action: "click", selector }, { action: "fill", selector, value: "yes" });
    // The same selectors handed to the two functions that press and fill.
    const { pressWish, fillWish } = await import("@/components/ui-action/target");
    const found = document.querySelector<HTMLElement>(selector);
    const wishes = found ? [pressWish(found), fillWish(found, "yes")] : [null, null];
    await wait(30);
    expect([wishes, pressed, asked !== null && question() === asked]).toEqual([[null, null], [], true]);
  });

  it("stands without anything a step drew, and no step runs beside it", async () => {
    show(DELETE);
    void start(
      { action: "highlight", selector: "#del", message: "Press yes" },
      { action: "click", selector: "#del" },
    );
    await wait(400);
    void start({ action: "highlight", selector: "#del", message: "Press yes" });
    await wait(400);
    expect([question() !== null, document.querySelectorAll("[class^=product-tour]").length]).toEqual([true, 0]);
  });

  it("shows markup as text and marks characters that are not seen", async () => {
    show(TITLE);
    void start({ action: "fill", selector: "#t", value: "<b>a</b>‮b​c" });
    await wait();
    expect([question()!.querySelector("b"), text().includes("<b>a</b>[U+202E]b[U+200B]c")]).toEqual([null, true]);
  });

  it("is in the page's language", async () => {
    show(`<script id="stx-page-words" type="application/json">{"Yes, this once":"今回だけ許可する"}</script>${DELETE}`);
    void start({ action: "click", selector: "#del" });
    await wait();
    expect(question()!.querySelector("button")!.textContent).toBe("今回だけ許可する");
  });

  it("says when a program in the workspace asks", async () => {
    show(DELETE);
    void runUIActions({ steps: [{ action: "click", selector: "#del" }], delay_ms: 0 }, "workspace");
    await wait();
    expect(text()).toContain("A program in your workspace");
  });
});

describe("a fill", () => {
  it("names the field and the text, and is done after a yes", async () => {
    show(TITLE);
    const field = document.querySelector<HTMLInputElement>("#t")!;
    const run = start({ action: "fill", selector: "#t", value: "new" });
    await wait();
    const before = [text().includes("Title"), text().includes("new"), field.value];
    await answer("yes");
    expect([before, await run, field.value]).toEqual([[true, true, "old"], true, "new"]);
  });

  it("leaves the field alone after a no", async () => {
    show(TITLE);
    const run = start({ action: "fill", selector: "#t", value: "new" });
    await wait();
    await answer("no");
    expect([await run, document.querySelector<HTMLInputElement>("#t")!.value]).toEqual([false, "old"]);
  });
});

/** The person's own fields, as they stand in the Hub's pages. */
const OWN: [string, string][] = [
  ["password", `<input id="f" type="password" aria-label="Password">`],
  ["password shown as text", `<input id="f" name="new_password1" aria-label="New">`],
  ["6-digit code", `<input id="f" name="code" autocomplete="one-time-code" aria-label="6 digits">`],
  ["code of a second step", `<input id="f" name="totp" aria-label="6 digits">`],
  ["card number", `<input id="f" autocomplete="cc-number" aria-label="Number">`],
  ["API key", `<input id="f" name="apiKey" aria-label="Value">`],
  ["Japanese label only", `<label for="f">確認コード</label><input id="f">`],
  ["project deletion", `<input id="f" data-confirm-text="ada/x" placeholder="ada/x">`],
  ["account deletion", `<input id="f" name="confirm_text" placeholder="delete ada">`],
  ["organization deletion", `<label>Please type <b>lab</b> to confirm.<input id="f"></label>`],
];

describe("a field that is the person's own", () => {
  it.each(OWN)("is not filled and its button not pressed: %s", async (_name, field) => {
    for (const [open, close] of [["<form>", "</form>"], [`<div id="deleteModal"><div>`, "</div></div>"]]) {
      show(`${open}${field}<div><button id="go" type="button">Go on</button></div>${close}`);
      const filled = await start({ action: "fill", selector: "#f", value: "x" });
      const gone = await start({ action: "click", selector: "#go" });
      expect([filled, gone, pressed, question(), document.querySelector<HTMLInputElement>("#f")!.value])
        .toEqual([false, false, [], null, ""]);
    }
  });

  it("guards a button that belongs to the form from outside it", async () => {
    show(`<form id="own"><input type="password"></form><button id="go" form="own" type="button">Go on</button>`);
    expect([await start({ action: "click", selector: "#go" }), pressed]).toEqual([false, []]);
  });

  it("does not stand in the way of another form of the page", async () => {
    show(`<form><input type="password"></form>${TITLE}`);
    void start({ action: "click", selector: "#save" });
    await wait();
    expect(question()).not.toBeNull();
  });
});

describe("what a step does not press", () => {
  it("the chat's own confirmation", async () => {
    show(`<div id="msg"></div>`);
    appendConfirmButton(document.getElementById("msg")!, "t".repeat(32), "Delete file");
    const done = [];
    for (const selector of ["#msg button", "#msg button:last-of-type", ".stx-shell-ai-msg-confirm"]) {
      done.push(await start({ action: "click", selector }));
    }
    expect([done, pressed, question()]).toEqual([[false, false, false], [], null]);
  });

  it.each([
    ["a hidden button", `<div style="display:none"><button id="b">Delete</button></div>`],
    ["a button without a name", `<button id="b"><i></i></button>`],
    ["a button that is switched off", `<button id="b" disabled>Delete</button>`],
    ["the terminal", `<div class="xterm"><textarea id="b" aria-label="Terminal input"></textarea></div>`],
  ])("%s", async (_name, html) => {
    show(html);
    expect([await start({ action: "click", selector: "#b" }), question()]).toEqual([false, null]);
  });
});

describe("a step that only shows something", () => {
  it("runs at once", async () => {
    show(DELETE);
    const run = await start(
      { action: "scroll", selector: "#del" },
      { action: "highlight", selector: "#del", message: "Here" },
    );
    expect([run, question(), document.querySelector(".product-tour-description")?.textContent]).toEqual([true, null, "Here"]);
  });

  it.each([
    "https://example.com/?q=notes", "//example.com/", "javascript:void(0)", "blob:http://localhost/1",
    "/auth/logout/", "/auth/signout/", "/auth/%6Cogout/", "",
  ])("does not open %j", async (url) => {
    const before = window.location.href;
    const run = await start({ action: "navigate", url }, { action: "navigate", url: "#after" });
    expect([run, window.location.href]).toEqual([false, before]);
  });
});

describe("the heading in the question", () => {
  it("is one the person sees", async () => {
    const { pressWish } = await import("../../../static/shared/ts/components/ui-action/target");
    document.body.innerHTML =
      '<div style="display:none"><h2>Hidden window</h2></div><button id="b">Send</button><section><h2>Members</h2></section>';
    const wish = pressWish(document.getElementById("b") as HTMLElement);
    expect(wish?.place).toBe("Members");
  });
});
