/**
 * What a step may press or fill, and how the question names it.
 *
 * Fields for a password, a code, a payment or a typed confirmation are the
 * person's own to fill, and so are the buttons beside them. Both functions
 * return null for those, and for anything that cannot be seen or named.
 */

/** On an element that only the person answers (a question, a permission). */
export const PERSON_ONLY = "data-person-only";

export interface Wish {
  kind: "press" | "fill";
  element: HTMLElement;
  /** The button's text or the field's label, as shown on the page. */
  name: string;
  /** The heading the element stands under. */
  place: string;
  /** Where a link leads. */
  address: string;
  /** The text to fill in, whole. */
  value: string;
  run: () => void;
}

type Field = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;

const CONTROLS =
  "a[href], button, input, select, textarea, label, summary, [onclick], [role=button], " +
  "[role=link], [role=menuitem], [role=option], [role=tab], [role=checkbox], [role=switch]";
/** What belongs together: a form, or a dialog that is not built as one. */
const GROUPS =
  "form, dialog, [role=dialog], [role=alertdialog], [aria-modal=true], " +
  "[class*=modal i], [id*=modal i]";
const FILLABLE = new Set([
  "text", "search", "email", "url", "tel", "number",
  "date", "time", "datetime-local", "month", "week",
]);
const OWN_WORDS = new Set([
  "passwd", "pwd", "passcode", "passphrase", "pin", "otp", "totp", "mfa", "code", "codes",
  "token", "secret", "credential", "credentials", "key", "cc", "card", "cvc", "cvv", "csc", "iban",
]);
const OWN_STARTS = /^(?:password|confirm|cardnumber|apikey)/;
const OWN_JAPANESE = /パスワード|暗証|コード|トークン|シークレット|秘密|キー|カード|口座|確認/;
const LONGEST_NAME = 160;
const LONGEST_VALUE = 5000;

/** One line, without characters that are not seen or turn the reading order. */
function plain(text: string | null | undefined): string {
  return (text ?? "").replace(/[\p{Cc}\p{Cf}\s]+/gu, " ").trim();
}

function shortened(text: string): string {
  return text.length > LONGEST_NAME ? `${text.slice(0, LONGEST_NAME)}…` : text;
}

function visibleText(element: HTMLElement): string {
  return plain(element.innerText ?? element.textContent);
}

function isField(element: Element): element is Field {
  return element.matches("input, textarea, select");
}

function labelOf(field: Field): string {
  const labels = [...(field.labels ?? [])].map(visibleText).filter(Boolean);
  const said = ["aria-label", "placeholder"].map((a) => plain(field.getAttribute(a)));
  return labels.join(" ") || said[0] || said[1];
}

/** Whether only the person fills this field. */
function isOwnField(field: Field): boolean {
  if (field.type === "hidden") return false;
  if (field.type === "password") return true;
  if (field.matches("[data-confirm-text], [data-expected-text]")) return true;
  const said = [
    ...["name", "id", "autocomplete", "placeholder", "aria-label"].map(
      (a) => field.getAttribute(a) ?? "",
    ),
    ...[...(field.labels ?? [])].map((label) => label.textContent ?? ""),
  ].join(" ");
  const words = said
    .replace(/(\p{Ll})(\p{Lu})/gu, "$1 $2")
    .toLowerCase()
    .split(/[^a-z]+/);
  return OWN_JAPANESE.test(said) || words.some((w) => OWN_WORDS.has(w) || OWN_STARTS.test(w));
}

/** The forms and dialogs an element belongs to. */
function groupsOf(element: HTMLElement): Element[] {
  const groups: Element[] = [];
  for (let at = element.parentElement; at && at !== document.body; at = at.parentElement) {
    if (at.matches(GROUPS)) groups.push(at);
  }
  const form = (element as HTMLButtonElement).form;
  return form ? [...groups, form] : groups;
}

function hasOwnField(group: Element): boolean {
  const listed = group instanceof HTMLFormElement ? [...group.elements] : [];
  return [...listed, ...group.querySelectorAll("input, textarea, select")].some(
    (field) => isField(field) && isOwnField(field),
  );
}

function isShown(element: HTMLElement): boolean {
  for (let at: Element | null = element; at; at = at.parentElement) {
    const style = getComputedStyle(at);
    if (style.display === "none" || style.opacity === "0") return false;
  }
  return getComputedStyle(element).visibility !== "hidden";
}

/** Not for steps: not on the page, not seen, switched off, or the person's own. */
function isOff(element: HTMLElement): boolean {
  return (
    !element.isConnected ||
    !isShown(element) ||
    element.matches(":disabled, [aria-disabled=true]") ||
    element.closest(`[${PERSON_ONLY}], [inert], .xterm`) !== null
  );
}

/** The heading, as the person sees it, of the nearest part of the page that has one. */
function placeOf(element: HTMLElement): string {
  for (let at = element.parentElement; at; at = at.parentElement) {
    const headings = at.querySelectorAll<HTMLElement>("h1, h2, h3, h4, legend");
    const seen = [...headings].find((heading) => isShown(heading) && visibleText(heading));
    if (seen) return shortened(visibleText(seen));
  }
  return "";
}

function nameOf(control: HTMLElement): string {
  if (isField(control)) {
    const isButton = control.matches("[type=submit], [type=button], [type=reset]");
    return isButton ? plain(control.value) : labelOf(control);
  }
  const image = control.querySelector("img[alt]")?.getAttribute("alt");
  const shown = visibleText(control) || plain(image);
  const said = ["aria-label", "title"].map((a) => plain(control.getAttribute(a)));
  return [...new Set([shown, ...said])].filter(Boolean).join(" – ");
}

/**
 * Pressing the control *found* belongs to. The control itself is pressed, not
 * the part of it a step named, so that what is asked is what happens.
 */
export function pressWish(found: HTMLElement): Wish | null {
  const near = found.closest<HTMLElement>(CONTROLS) ?? found;
  const element = near instanceof HTMLLabelElement && near.control ? near.control : near;
  const name = shortened(nameOf(element));
  if (!name || isOff(element) || element.matches("[type=file]")) return null;
  if (isField(element) && isOwnField(element)) return null;
  if (groupsOf(element).some(hasOwnField)) return null;
  return {
    kind: "press",
    element,
    name,
    place: placeOf(element),
    address: element instanceof HTMLAnchorElement ? element.href : "",
    value: "",
    run: () => element.click(),
  };
}

/** Filling *value* into the field *element*. */
export function fillWish(element: HTMLElement, value: string): Wish | null {
  if (!isField(element) || isOff(element) || isOwnField(element)) return null;
  if (value.length > LONGEST_VALUE) return null;
  let shown = value;
  if (element instanceof HTMLSelectElement) {
    const option = [...element.options].find((o) => o.value === value && !o.disabled);
    if (!option) return null;
    shown = plain(option.text);
  } else if (
    element.readOnly ||
    (element instanceof HTMLInputElement && !FILLABLE.has(element.type))
  ) {
    return null;
  }
  const name = shortened(labelOf(element));
  if (!name) return null;
  return {
    kind: "fill",
    element,
    name,
    place: placeOf(element),
    address: "",
    value: shown,
    run: () => {
      element.focus();
      element.value = value;
      element.dispatchEvent(new Event("input", { bubbles: true }));
      element.dispatchEvent(new Event("change", { bubbles: true }));
    },
  };
}
