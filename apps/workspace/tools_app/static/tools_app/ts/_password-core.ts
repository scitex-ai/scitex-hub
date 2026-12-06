/**
 * Password generation, pure and local.
 *
 * Nothing here talks to a server, writes to storage or logs: a generated value
 * exists only in the caller's memory. The rule set (alphabets, limits) is
 * passed in; its single source is the scitex-security package
 * (scitex_security.password.rules), which the view passes to the page.
 */

export interface PasswordClassRule {
  name: string;
  alphabet: string;
  default: boolean;
  editable: boolean;
}

export interface PasswordRules {
  length: { default: number; min: number; max: number };
  count: { default: number; min: number; max: number };
  classes: PasswordClassRule[];
  symbols_allowed: string;
  look_alike: { characters: string; default: boolean };
}

export interface PasswordOptions {
  length: number;
  /** Class name -> enabled. A class missing here is off. */
  enabled: Record<string, boolean>;
  /** Replaces the alphabet of every editable class (the symbols). */
  allowedSymbols: string;
  avoidLookAlike: boolean;
}

/** Fills the buffer with random 32-bit values and returns it. */
export type RandomFill = (buffer: Uint32Array) => Uint32Array;

export class PasswordOptionsError extends Error {
  constructor(public readonly code: "no_classes" | "length") {
    super(code);
    this.name = "PasswordOptionsError";
  }
}

/** Redraws before giving up; one candidate is accepted with p > 0.1. */
const MAX_CANDIDATES = 10000;
const UINT32_RANGE = 0x100000000;

export const cryptoFill: RandomFill = (buffer) =>
  globalThis.crypto.getRandomValues(buffer);

export function defaultOptions(rules: PasswordRules): PasswordOptions {
  const symbols = rules.classes.find((c) => c.editable);
  return {
    length: rules.length.default,
    enabled: Object.fromEntries(rules.classes.map((c) => [c.name, c.default])),
    allowedSymbols: symbols ? symbols.alphabet : "",
    avoidLookAlike: rules.look_alike.default,
  };
}

/** The symbols a user typed, reduced to the allowed ones, each once. */
export function cleanSymbols(rules: PasswordRules, typed: string): string {
  const kept = [...typed].filter((c) => rules.symbols_allowed.includes(c));
  return [...new Set(kept)].join("");
}

/** The alphabet of each enabled class, in rule order; empty ones are dropped. */
export function classAlphabets(
  rules: PasswordRules,
  options: PasswordOptions,
): string[] {
  const out: string[] = [];
  for (const rule of rules.classes) {
    if (!options.enabled[rule.name]) continue;
    const source = rule.editable
      ? cleanSymbols(rules, options.allowedSymbols)
      : rule.alphabet;
    const alphabet = [...new Set(source)]
      .filter(
        (c) =>
          !(options.avoidLookAlike && rules.look_alike.characters.includes(c)),
      )
      .join("");
    if (alphabet.length > 0) out.push(alphabet);
  }
  return out;
}

/**
 * A uniform integer in [0, n). A draw at or above the largest multiple of n
 * below 2^32 is discarded and redrawn, so there is no modulo bias.
 */
export function randomIndex(n: number, fill: RandomFill = cryptoFill): number {
  if (!Number.isInteger(n) || n < 1 || n > UINT32_RANGE) {
    throw new RangeError("n must be an integer from 1 to 2^32");
  }
  const limit = UINT32_RANGE - (UINT32_RANGE % n);
  const buffer = new Uint32Array(1);
  for (;;) {
    fill(buffer);
    if (buffer[0] < limit) return buffer[0] % n;
  }
}

/**
 * One password with at least one character from each enabled class. A
 * candidate that misses a class is redrawn whole, so every valid password is
 * equally likely.
 */
export function generatePassword(
  rules: PasswordRules,
  options: PasswordOptions,
  fill: RandomFill = cryptoFill,
): string {
  const { length } = options;
  if (
    !Number.isInteger(length) ||
    length < rules.length.min ||
    length > rules.length.max
  ) {
    throw new PasswordOptionsError("length");
  }
  const alphabets = classAlphabets(rules, options);
  if (alphabets.length === 0) throw new PasswordOptionsError("no_classes");
  const pool = alphabets.join("");
  for (let candidate = 0; candidate < MAX_CANDIDATES; candidate += 1) {
    const chars = Array.from(
      { length },
      () => pool[randomIndex(pool.length, fill)],
    );
    if (alphabets.every((a) => chars.some((c) => a.includes(c)))) {
      return chars.join("");
    }
  }
  throw new Error("random source did not produce a valid password");
}

export function generatePasswords(
  rules: PasswordRules,
  options: PasswordOptions,
  count: number,
  fill: RandomFill = cryptoFill,
): string[] {
  const n = clampInt(count, rules.count.min, rules.count.max);
  return Array.from({ length: n }, () =>
    generatePassword(rules, options, fill),
  );
}

/**
 * log2 of the number of passwords the rules can produce: all strings over the
 * pool, less those that miss a class (inclusion-exclusion).
 */
export function entropyBits(alphabets: string[], length: number): number {
  const pool = alphabets.reduce((sum, a) => sum + a.length, 0);
  if (pool === 0 || length < alphabets.length) return 0;
  let kept = 0;
  for (let mask = 0; mask < 1 << alphabets.length; mask += 1) {
    let missing = 0;
    let sign = 1;
    alphabets.forEach((a, i) => {
      if (mask & (1 << i)) {
        missing += a.length;
        sign = -sign;
      }
    });
    kept += sign * ((pool - missing) / pool) ** length;
  }
  return length * Math.log2(pool) + Math.log2(kept);
}

export function clampInt(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return min;
  return Math.min(max, Math.max(min, Math.round(value)));
}
