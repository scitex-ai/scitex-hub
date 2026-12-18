/**
 * Password generator page (/apps/tools/generate-password/).
 *
 * Everything happens in this page: the value is generated with the browser's
 * random source, shown, and copied to the clipboard on request. It is never
 * sent, stored or logged.
 */
import {
  type PasswordOptions,
  PasswordOptionsError,
  type PasswordRules,
  clampInt,
  classAlphabets,
  cleanSymbols,
  entropyBits,
  generatePasswords,
} from "./_password-core";

const COPIED_MS = 1500;

function byId<T extends HTMLElement>(id: string): T {
  return document.getElementById(id) as T;
}

async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // Embedded frames and older browsers: copy through a temporary field.
    const field = document.createElement("textarea");
    field.value = text;
    field.setAttribute("readonly", "");
    field.style.position = "fixed";
    field.style.opacity = "0";
    document.body.appendChild(field);
    field.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch {
      ok = false;
    }
    field.remove();
    return ok;
  }
}

export function initPasswordGenerator(root: HTMLElement): void {
  const rules: PasswordRules = JSON.parse(
    byId("pwgen-rules").textContent || "{}",
  );
  const output = byId<HTMLUListElement>("pwgenOutput");
  const entropy = byId("pwgenEntropy");
  const error = byId("pwgenError");
  const copy = byId<HTMLButtonElement>("pwgenCopy");
  const copyLabel = byId("pwgenCopyLabel");
  const refresh = byId<HTMLButtonElement>("pwgenRefresh");
  const lengthRange = byId<HTMLInputElement>("pwgenLength");
  const lengthNumber = byId<HTMLInputElement>("pwgenLengthNumber");
  const allowed = byId<HTMLInputElement>("pwgenAllowed");
  const lookAlike = byId<HTMLInputElement>("pwgenLookAlike");
  const count = byId<HTMLInputElement>("pwgenCount");
  const classBoxes = Array.from(
    root.querySelectorAll<HTMLInputElement>("input[data-pwgen-class]"),
  );
  let passwords: string[] = [];
  let copiedTimer: number | undefined;

  function readOptions(): PasswordOptions {
    return {
      length: clampInt(
        Number(lengthNumber.value),
        rules.length.min,
        rules.length.max,
      ),
      enabled: Object.fromEntries(
        classBoxes.map((box) => [box.dataset.pwgenClass || "", box.checked]),
      ),
      allowedSymbols: allowed.value,
      avoidLookAlike: lookAlike.checked,
    };
  }

  function resetCopy(): void {
    window.clearTimeout(copiedTimer);
    copyLabel.textContent = copy.dataset.labelCopy || "";
    copy.classList.remove("copied");
  }

  function render(): void {
    resetCopy();
    const options = readOptions();
    const symbolsOn = classBoxes.some(
      (box) =>
        box.checked &&
        rules.classes.some(
          (c) => c.editable && c.name === box.dataset.pwgenClass,
        ),
    );
    allowed.disabled = !symbolsOn;
    try {
      passwords = generatePasswords(rules, options, Number(count.value));
    } catch (problem) {
      if (!(problem instanceof PasswordOptionsError)) throw problem;
      passwords = [];
    }
    output.replaceChildren(
      ...passwords.map((value) => {
        const item = document.createElement("li");
        item.textContent = value;
        return item;
      }),
    );
    const ok = passwords.length > 0;
    error.hidden = ok;
    entropy.hidden = !ok;
    copy.disabled = !ok;
    if (ok) {
      const bits = Math.floor(
        entropyBits(classAlphabets(rules, options), options.length),
      );
      entropy.textContent = (entropy.dataset.template || "{bits}").replace(
        "{bits}",
        String(bits),
      );
    }
  }

  function setLength(raw: string): void {
    const value = clampInt(Number(raw), rules.length.min, rules.length.max);
    lengthRange.value = String(value);
    lengthNumber.value = String(value);
    render();
  }

  lengthRange.addEventListener("input", () => setLength(lengthRange.value));
  lengthNumber.addEventListener("change", () => setLength(lengthNumber.value));
  count.addEventListener("change", () => {
    count.value = String(
      clampInt(Number(count.value), rules.count.min, rules.count.max),
    );
    render();
  });
  allowed.addEventListener("input", render);
  allowed.addEventListener("change", () => {
    allowed.value = cleanSymbols(rules, allowed.value);
  });
  lookAlike.addEventListener("change", render);
  classBoxes.forEach((box) => box.addEventListener("change", render));
  refresh.addEventListener("click", render);
  copy.addEventListener("click", async () => {
    if (passwords.length === 0) return;
    if (!(await copyText(passwords.join("\n")))) return;
    copyLabel.textContent = copy.dataset.labelCopied || "";
    copy.classList.add("copied");
    window.clearTimeout(copiedTimer);
    copiedTimer = window.setTimeout(resetCopy, COPIED_MS);
  });

  render();
  // The load-error banner treats a press here as a dead click until this is set.
  root.setAttribute("data-stx-ready", "");
}

const page = document.getElementById("pwgen");
if (page) initPasswordGenerator(page);
