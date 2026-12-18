// Reference password generator: plain JavaScript, no dependencies.
//
// Paste it into a browser console or a Node.js (>= 19) script and call
// generatePassword() to generate without any network call. It follows the
// same rules as the SciTeX password generator page, which generates in the
// browser.

const LOWER = "abcdefghijklmnopqrstuvwxyz";
const UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
const DIGITS = "0123456789";
const SYMBOLS = "!@.?_";
const SYMBOLS_ALLOWED = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~";
const LOOK_ALIKE = "0Oo1lI|";
const LENGTH_DEFAULT = 32;
const LENGTH_MIN = 8;
const LENGTH_MAX = 128;

// The alphabet of each enabled class, in order; empty classes are dropped.
function classAlphabets(options = {}) {
  const o = {
    lower: true,
    upper: true,
    digits: true,
    symbols: true,
    allowedSymbols: SYMBOLS,
    avoidLookAlike: false,
    ...options,
  };
  const chosen = [];
  if (o.lower) chosen.push(LOWER);
  if (o.upper) chosen.push(UPPER);
  if (o.digits) chosen.push(DIGITS);
  if (o.symbols) {
    chosen.push([...o.allowedSymbols].filter((c) => SYMBOLS_ALLOWED.includes(c)).join(""));
  }
  return chosen
    .map((alphabet) =>
      [...new Set(alphabet)].filter((c) => !(o.avoidLookAlike && LOOK_ALIKE.includes(c))).join(""),
    )
    .filter((alphabet) => alphabet.length > 0);
}

// A uniform integer in [0, n): values at or above the largest multiple of n
// are redrawn, so there is no modulo bias.
function randomIndex(n) {
  const limit = 0x100000000 - (0x100000000 % n);
  const buffer = new Uint32Array(1);
  for (;;) {
    crypto.getRandomValues(buffer);
    if (buffer[0] < limit) return buffer[0] % n;
  }
}

// One password with at least one character from each enabled class. A
// candidate that misses a class is redrawn whole, so every valid password is
// equally likely.
function generatePassword(length = LENGTH_DEFAULT, options = {}) {
  if (!Number.isInteger(length) || length < LENGTH_MIN || length > LENGTH_MAX) {
    throw new RangeError(`length must be ${LENGTH_MIN} to ${LENGTH_MAX}`);
  }
  const alphabets = classAlphabets(options);
  if (alphabets.length === 0) throw new RangeError("enable at least one character class");
  const pool = alphabets.join("");
  for (;;) {
    const chars = Array.from({ length }, () => pool[randomIndex(pool.length)]);
    if (alphabets.every((alphabet) => chars.some((c) => alphabet.includes(c)))) {
      return chars.join("");
    }
  }
}
