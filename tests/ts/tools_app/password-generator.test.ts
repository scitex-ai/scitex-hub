/**
 * Password generator: the browser-side logic and the page.
 *
 * The real functions run with the real random source (Web Crypto). The only
 * stand-ins are for the page's surroundings: a scripted random source to reach
 * the redraw branch of randomIndex, and spies on the network and the clipboard
 * to prove the page calls the first never and the second on Copy.
 */
import { readFileSync } from "fs";
import { resolve } from "path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  PasswordOptionsError,
  type PasswordOptions,
  type PasswordRules,
  classAlphabets,
  cleanSymbols,
  defaultOptions,
  entropyBits,
  generatePassword,
  generatePasswords,
  randomIndex,
} from "../../../apps/workspace/tools_app/static/tools_app/ts/_password-core";

// Copies of scitex_security.password's rule set and JavaScript reference code;
// tests/apps/workspace/tools_app/test_password_fixtures.py fails if either drifts.
const FIXTURES = resolve(__dirname, "fixtures");
const RULES: PasswordRules = JSON.parse(
  readFileSync(resolve(FIXTURES, "password-rules.json"), "utf-8"),
);
const ALPHABET = Object.fromEntries(RULES.classes.map((c) => [c.name, c.alphabet]));

function options(over: Partial<PasswordOptions> = {}): PasswordOptions {
  return { ...defaultOptions(RULES), ...over };
}

function only(...names: string[]): Record<string, boolean> {
  return Object.fromEntries(RULES.classes.map((c) => [c.name, names.includes(c.name)]));
}

function many(n: number, o: PasswordOptions): string[] {
  return Array.from({ length: n }, () => generatePassword(RULES, o));
}

describe("password core", () => {
  it("defaults to the rule set's length", () => {
    expect(generatePassword(RULES, options())).toHaveLength(RULES.length.default);
  });

  it.each([8, 9, 32, 128])("has every enabled class at length %i", (length) => {
    const o = options({ length });
    const alphabets = classAlphabets(RULES, o);
    const missing = many(200, o).filter(
      (p) => !alphabets.every((a) => [...p].some((c) => a.includes(c))),
    );
    expect(missing).toEqual([]);
  });

  it("uses no character outside the enabled alphabets", () => {
    const o = options({ length: 128 });
    const pool = new Set(classAlphabets(RULES, o).join(""));
    const outside = [...new Set(many(50, o).join(""))].filter((c) => !pool.has(c));
    expect(outside).toEqual([]);
  });

  it.each(["lower", "upper", "digits", "symbols"])("never uses a disabled class (%s)", (off) => {
    const o = options({ length: 64, enabled: { ...defaultOptions(RULES).enabled, [off]: false } });
    const used = new Set(many(50, o).join(""));
    expect([...ALPHABET[off]].filter((c) => used.has(c))).toEqual([]);
  });

  it("uses only the allowed symbols", () => {
    const o = options({ length: 64, allowedSymbols: "-#" });
    const symbols = [...new Set(many(50, o).join(""))].filter((c) => !/[a-zA-Z0-9]/.test(c));
    expect(symbols.sort()).toEqual(["#", "-"]);
  });

  it("drops typed characters that are not allowed symbols, and repeats", () => {
    expect(cleanSymbols(RULES, "a1 é あ--##")).toBe("-#");
  });

  it("excludes look-alike characters on request", () => {
    const o = options({ length: 128, allowedSymbols: "|!-", avoidLookAlike: true });
    const used = new Set(many(50, o).join(""));
    expect([...RULES.look_alike.characters].filter((c) => used.has(c))).toEqual([]);
  });

  it("drops a class that has no character left", () => {
    const o = options({ enabled: only("digits", "symbols"), allowedSymbols: "|", avoidLookAlike: true });
    expect(classAlphabets(RULES, o)).toEqual(["23456789"]);
  });

  it("refuses when no class is enabled", () => {
    const attempt = () => generatePassword(RULES, options({ enabled: only() }));
    expect(attempt).toThrowError(new PasswordOptionsError("no_classes"));
  });

  it.each([0, 7, 129, 12.5])("refuses length %s", (length) => {
    const attempt = () => generatePassword(RULES, options({ length }));
    expect(attempt).toThrowError(new PasswordOptionsError("length"));
  });

  it("does not repeat itself", () => {
    expect(new Set(many(100, options())).size).toBe(100);
  });

  it("makes the requested number of passwords, clamped to the limits", () => {
    const counts = [1, 10, 99].map((n) => generatePasswords(RULES, options(), n).length);
    expect(counts).toEqual([1, 10, RULES.count.max]);
  });

  it("draws digits uniformly", () => {
    // One class, so the one-of-each rule conditions nothing: each digit has
    // probability 1/10. chi-square (9 d.f.) exceeds 60 with p < 1e-9.
    const o = options({ length: 24, enabled: only("digits") });
    const counts = new Map<string, number>();
    for (const c of many(2000, o).join("")) counts.set(c, (counts.get(c) || 0) + 1);
    const expected = (2000 * 24) / 10;
    const chi = [..."0123456789"].reduce(
      (sum, d) => sum + ((counts.get(d) || 0) - expected) ** 2 / expected,
      0,
    );
    expect(chi).toBeLessThan(60);
  });

  it("randomIndex stays in range and reaches every value", () => {
    const seen = new Set(Array.from({ length: 2000 }, () => randomIndex(7)));
    expect([...seen].sort()).toEqual([0, 1, 2, 3, 4, 5, 6]);
  });

  it("randomIndex redraws a value in the biased tail instead of folding it", () => {
    // 2^32 = 3 * 1431655765 + 1: the one value 0xFFFFFFFF would make 0 more
    // likely than 1 and 2 under a plain modulo. It must be discarded.
    const scripted = [0xffffffff, 5];
    const fill = (buffer: Uint32Array) => {
      buffer[0] = scripted.shift() as number;
      return buffer;
    };
    expect([randomIndex(3, fill), scripted.length]).toEqual([2, 0]);
  });

  it("entropy of one class is length x log2(size)", () => {
    expect(entropyBits(["0123456789"], 12)).toBeCloseTo(12 * Math.log2(10), 9);
  });

  it("entropy counts only passwords that have every class", () => {
    // Two one-character classes at length 2: "ab" and "ba", so 1 bit.
    expect(entropyBits(["a", "b"], 2)).toBeCloseTo(1, 9);
  });

  it("entropy stays finite at the longest length", () => {
    const bits = entropyBits(classAlphabets(RULES, options()), RULES.length.max);
    expect(bits).toBeGreaterThan(770);
  });
});

describe("JavaScript reference snippet", () => {
  const source = readFileSync(resolve(FIXTURES, "password-reference.javascript"), "utf-8");
  const reference = new Function(
    `${source}\nreturn { generatePassword, classAlphabets, LENGTH_DEFAULT };`,
  )() as {
    generatePassword: (length?: number, options?: Record<string, unknown>) => string;
    classAlphabets: (options?: Record<string, unknown>) => string[];
    LENGTH_DEFAULT: number;
  };

  it("builds the same alphabets as the page for the defaults", () => {
    expect(reference.classAlphabets()).toEqual(classAlphabets(RULES, options()));
  });

  it("builds the same alphabets as the page for custom options", () => {
    const page = classAlphabets(RULES, options({ allowedSymbols: "|-#a", avoidLookAlike: true }));
    expect(reference.classAlphabets({ allowedSymbols: "|-#a", avoidLookAlike: true })).toEqual(page);
  });

  it("generates the default length with every class", () => {
    const alphabets = reference.classAlphabets();
    const bad = Array.from({ length: 100 }, () => reference.generatePassword()).filter(
      (p) =>
        p.length !== RULES.length.default ||
        !alphabets.every((a) => [...p].some((c) => a.includes(c))),
    );
    expect(bad).toEqual([]);
  });

  it("refuses a length outside the limits", () => {
    expect(() => reference.generatePassword(7)).toThrow(RangeError);
  });
});

describe("password page", () => {
  const PAGE = `
    <div id="pwgen">
      <ul id="pwgenOutput"></ul>
      <span id="pwgenEntropy" data-template="Strength: {bits} bits"></span>
      <span id="pwgenError" hidden>Choose at least one character type.</span>
      <button id="pwgenCopy" data-label-copy="Copy" data-label-copied="Copied"><span id="pwgenCopyLabel">Copy</span></button>
      <button id="pwgenRefresh"></button>
      <input id="pwgenLength" type="range" min="8" max="128" value="32">
      <input id="pwgenLengthNumber" type="number" min="8" max="128" value="32">
      ${RULES.classes.map((c) => `<input type="checkbox" data-pwgen-class="${c.name}" checked>`).join("")}
      <input id="pwgenAllowed" type="text" value="!@.?_">
      <input id="pwgenLookAlike" type="checkbox">
      <input id="pwgenCount" type="number" min="1" max="10" value="1">
    </div>
    <script id="pwgen-rules" type="application/json"></script>`;

  const network = {
    fetch: vi.fn(),
    open: vi.fn(),
    beacon: vi.fn(),
  };
  const writeText = vi.fn().mockResolvedValue(undefined);

  function shown(): string[] {
    return [...document.querySelectorAll("#pwgenOutput li")].map((li) => li.textContent || "");
  }

  function change(id: string, value: string | boolean): void {
    const field = document.getElementById(id) as HTMLInputElement;
    if (typeof value === "boolean") field.checked = value;
    else field.value = value;
    field.dispatchEvent(new Event("input"));
    field.dispatchEvent(new Event("change"));
  }

  beforeEach(async () => {
    document.body.innerHTML = PAGE;
    document.getElementById("pwgen-rules")!.textContent = JSON.stringify(RULES);
    Object.values(network).forEach((spy) => spy.mockClear());
    writeText.mockClear();
    vi.stubGlobal("fetch", network.fetch);
    vi.stubGlobal(
      "XMLHttpRequest",
      class {
        open = network.open;
        send = network.open;
      },
    );
    Object.defineProperty(navigator, "sendBeacon", { value: network.beacon, configurable: true });
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    vi.resetModules();
    await import("../../../apps/workspace/tools_app/static/tools_app/ts/password-generator");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    document.body.replaceChildren();
  });

  it("shows a password on load", () => {
    expect(shown().map((p) => p.length)).toEqual([RULES.length.default]);
  });

  it("shows the entropy in whole bits", () => {
    expect(document.getElementById("pwgenEntropy")!.textContent).toBe("Strength: 193 bits");
  });

  it("makes a new password on request", () => {
    const before = shown()[0];
    document.getElementById("pwgenRefresh")!.click();
    expect(shown()[0]).not.toBe(before);
  });

  it("follows the length and the count", () => {
    change("pwgenLengthNumber", "16");
    change("pwgenCount", "3");
    expect(shown().map((p) => p.length)).toEqual([16, 16, 16]);
  });

  it("clamps a length typed outside the limits", () => {
    change("pwgenLengthNumber", "999");
    expect(shown()[0]).toHaveLength(RULES.length.max);
  });

  it("follows the allowed symbols", () => {
    change("pwgenAllowed", "-");
    change("pwgenLengthNumber", "128");
    expect([...new Set(shown()[0])].filter((c) => !/[a-zA-Z0-9]/.test(c))).toEqual(["-"]);
  });

  it("asks for a character type when none is chosen, and disables Copy", () => {
    document
      .querySelectorAll<HTMLInputElement>("input[data-pwgen-class]")
      .forEach((box) => {
        box.checked = false;
        box.dispatchEvent(new Event("change"));
      });
    const state = [
      shown().length,
      document.getElementById("pwgenError")!.hidden,
      (document.getElementById("pwgenCopy") as HTMLButtonElement).disabled,
    ];
    expect(state).toEqual([0, false, true]);
  });

  it("copies exactly what is shown and says so", async () => {
    change("pwgenCount", "2");
    document.getElementById("pwgenCopy")!.click();
    await vi.waitFor(() =>
      expect(document.getElementById("pwgenCopyLabel")!.textContent).toBe("Copied"),
    );
    expect(writeText.mock.calls).toEqual([[shown().join("\n")]]);
  });

  it("makes no network call when generating, changing options or copying", async () => {
    document.getElementById("pwgenRefresh")!.click();
    change("pwgenLengthNumber", "64");
    change("pwgenLookAlike", true);
    change("pwgenCount", "10");
    document.getElementById("pwgenCopy")!.click();
    await vi.waitFor(() => expect(writeText).toHaveBeenCalled());
    const calls = Object.values(network).map((spy) => spy.mock.calls.length);
    expect(calls).toEqual([0, 0, 0]);
  });
});
