"""Reference password generator: Python standard library only.

Copy this file and run it on your own machine to generate without any
network call. It follows the same rules as the SciTeX password generator page
(which generates in the browser) and is the code the SciTeX API runs for
POST /api/v1/hub/passwords/generate.

    python reference.py            # one 32-character password
    python reference.py 40 3       # three 40-character passwords
"""

from __future__ import annotations

import math
import secrets
import sys
from itertools import combinations

LOWER = "abcdefghijklmnopqrstuvwxyz"
UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
DIGITS = "0123456789"
SYMBOLS = "!@.?_"
SYMBOLS_ALLOWED = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
LOOK_ALIKE = "0Oo1lI|"
LENGTH_DEFAULT, LENGTH_MIN, LENGTH_MAX = 32, 8, 128


def class_alphabets(
    lower=True,
    upper=True,
    digits=True,
    symbols=True,
    allowed_symbols=SYMBOLS,
    avoid_look_alike=False,
):
    """The alphabet of each enabled class, in order; empty classes are dropped."""
    chosen = []
    if lower:
        chosen.append(LOWER)
    if upper:
        chosen.append(UPPER)
    if digits:
        chosen.append(DIGITS)
    if symbols:
        chosen.append("".join(c for c in allowed_symbols if c in SYMBOLS_ALLOWED))
    out = []
    for alphabet in chosen:
        unique = "".join(dict.fromkeys(alphabet))
        if avoid_look_alike:
            unique = "".join(c for c in unique if c not in LOOK_ALIKE)
        if unique:
            out.append(unique)
    return out


def generate_password(length=LENGTH_DEFAULT, **options):
    """One password with at least one character from each enabled class.

    ``secrets.choice`` is uniform over the pool. A candidate that misses a
    class is redrawn whole, so every valid password is equally likely.
    """
    if not LENGTH_MIN <= length <= LENGTH_MAX:
        raise ValueError(f"length must be {LENGTH_MIN} to {LENGTH_MAX}")
    alphabets = class_alphabets(**options)
    if not alphabets:
        raise ValueError("enable at least one character class")
    pool = "".join(alphabets)
    while True:
        chars = [secrets.choice(pool) for _ in range(length)]
        if all(any(c in alphabet for c in chars) for alphabet in alphabets):
            return "".join(chars)


def entropy_bits(alphabets, length):
    """log2 of the number of passwords the rules can produce."""
    pool = sum(len(a) for a in alphabets)
    kept = 0.0
    for size in range(len(alphabets) + 1):
        for missing in combinations(alphabets, size):
            rest = pool - sum(len(a) for a in missing)
            kept += (-1) ** size * (rest / pool) ** length
    return length * math.log2(pool) + math.log2(kept)


if __name__ == "__main__":
    wanted = int(sys.argv[1]) if len(sys.argv) > 1 else LENGTH_DEFAULT
    for _ in range(int(sys.argv[2]) if len(sys.argv) > 2 else 1):
        print(generate_password(wanted))
