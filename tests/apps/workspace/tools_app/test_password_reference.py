"""Password generator: the rule set and the Python reference implementation.

The reference code is what GET /api/v1/hub/password-rules hands to programs,
and what POST /api/v1/hub/passwords/generate runs.
These tests run the real functions with the real random source; nothing is
replaced. The JavaScript side has the same checks in
tests/ts/tools_app/password-generator.test.ts.
"""

from __future__ import annotations

import math
import re
from collections import Counter

import pytest

from apps.workspace.tools_app.password import reference, rules, snippets

RULES = rules()
CLASSES = {c["name"]: c["alphabet"] for c in RULES["classes"]}
JS = snippets()["javascript"]


def _js_constant(name):
    match = re.search(rf"^const {name} = (.+);$", JS, re.M)
    literal = match.group(1)
    if literal.startswith('"'):
        return literal[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return int(literal)


def test_python_reference_constants_match_the_rule_set():
    # Arrange
    expected = (
        CLASSES["lower"],
        CLASSES["upper"],
        CLASSES["digits"],
        CLASSES["symbols"],
        RULES["symbols_allowed"],
        RULES["look_alike"]["characters"],
        (RULES["length"]["default"], RULES["length"]["min"], RULES["length"]["max"]),
    )
    # Act
    actual = (
        reference.LOWER,
        reference.UPPER,
        reference.DIGITS,
        reference.SYMBOLS,
        reference.SYMBOLS_ALLOWED,
        reference.LOOK_ALIKE,
        (reference.LENGTH_DEFAULT, reference.LENGTH_MIN, reference.LENGTH_MAX),
    )
    # Assert
    assert actual == expected


def test_javascript_reference_constants_match_the_rule_set():
    # Arrange
    expected = (
        CLASSES["lower"],
        CLASSES["upper"],
        CLASSES["digits"],
        CLASSES["symbols"],
        RULES["symbols_allowed"],
        RULES["look_alike"]["characters"],
        (RULES["length"]["default"], RULES["length"]["min"], RULES["length"]["max"]),
    )
    # Act
    actual = (
        _js_constant("LOWER"),
        _js_constant("UPPER"),
        _js_constant("DIGITS"),
        _js_constant("SYMBOLS"),
        _js_constant("SYMBOLS_ALLOWED"),
        _js_constant("LOOK_ALIKE"),
        tuple(_js_constant(n) for n in ("LENGTH_DEFAULT", "LENGTH_MIN", "LENGTH_MAX")),
    )
    # Assert
    assert actual == expected


def test_the_rule_set_has_the_agreed_defaults_and_limits():
    # Arrange
    expected = (
        {"default": 32, "min": 8, "max": 128},
        {"default": 1, "min": 1, "max": 10},
    )
    # Act
    actual = (RULES["length"], RULES["count"])
    # Assert
    assert actual == expected


def test_the_allowed_symbols_are_the_printable_ascii_punctuation():
    # Arrange
    import string

    # Act
    allowed = RULES["symbols_allowed"]
    # Assert
    assert sorted(allowed) == sorted(string.punctuation)


def test_classes_do_not_overlap():
    # Arrange
    alphabets = [*CLASSES.values(), RULES["symbols_allowed"]][:3] + [
        RULES["symbols_allowed"]
    ]
    # Act
    joined = "".join(alphabets)
    # Assert
    assert len(joined) == len(set(joined))


def test_default_password_has_the_default_length():
    # Arrange
    expected = RULES["length"]["default"]
    # Act
    password = reference.generate_password()
    # Assert
    assert len(password) == expected


@pytest.mark.parametrize("length", [8, 9, 24, 128])
def test_every_enabled_class_appears_at_every_length(length):
    # Arrange
    alphabets = reference.class_alphabets()
    # Act
    passwords = [reference.generate_password(length) for _ in range(200)]
    # Assert
    assert all(any(c in a for c in p) for p in passwords for a in alphabets)


def test_no_character_outside_the_enabled_alphabets():
    # Arrange
    pool = set("".join(reference.class_alphabets()))
    # Act
    used = set("".join(reference.generate_password(128) for _ in range(50)))
    # Assert
    assert used <= pool


@pytest.mark.parametrize("off", ["lower", "upper", "digits", "symbols"])
def test_a_disabled_class_never_appears(off):
    # Arrange
    banned = set(CLASSES[off])
    # Act
    used = set(
        "".join(reference.generate_password(64, **{off: False}) for _ in range(50))
    )
    # Assert
    assert used & banned == set()


def test_only_the_allowed_symbols_are_used():
    # Arrange
    allowed = "-#"
    # Act
    used = set(
        "".join(
            reference.generate_password(64, allowed_symbols=allowed) for _ in range(50)
        )
    )
    # Assert
    assert {c for c in used if not c.isalnum()} == set(allowed)


def test_a_typed_symbol_that_is_not_punctuation_is_ignored():
    # Arrange
    typed = "a1 éあ-"
    # Act
    alphabets = reference.class_alphabets(
        lower=False, upper=False, digits=False, allowed_symbols=typed
    )
    # Assert
    assert alphabets == ["-"]


def test_look_alike_characters_are_excluded_on_request():
    # Arrange
    banned = set(RULES["look_alike"]["characters"])
    # Act
    used = set(
        "".join(
            reference.generate_password(
                128, allowed_symbols="|!-", avoid_look_alike=True
            )
            for _ in range(50)
        )
    )
    # Assert
    assert used & banned == set()


def test_no_enabled_class_is_refused():
    # Arrange
    options = {"lower": False, "upper": False, "digits": False, "symbols": False}
    # Act
    generate = reference.generate_password
    # Assert
    with pytest.raises(ValueError, match="at least one character class"):
        generate(**options)


@pytest.mark.parametrize("length", [0, 7, 129])
def test_a_length_outside_the_limits_is_refused(length):
    # Arrange
    message = f"length must be {RULES['length']['min']} to {RULES['length']['max']}"
    # Act
    generate = reference.generate_password
    # Assert
    with pytest.raises(ValueError, match=message):
        generate(length)


def test_two_passwords_differ():
    # Arrange
    count = 100
    # Act
    passwords = {reference.generate_password() for _ in range(count)}
    # Assert
    assert len(passwords) == count


def test_digits_are_drawn_uniformly():
    # Arrange: one class, so the "one of each class" rule conditions nothing
    # and every digit has probability 1/10. chi-square with 9 degrees of
    # freedom exceeds 60 with probability below 1e-9.
    draws = 2000 * 24
    # Act
    counts = Counter(
        "".join(
            reference.generate_password(24, lower=False, upper=False, symbols=False)
            for _ in range(2000)
        )
    )
    expected = draws / 10
    chi_square = sum((counts[d] - expected) ** 2 / expected for d in "0123456789")
    # Assert
    assert chi_square < 60


def test_entropy_of_one_class_is_length_times_log2_of_its_size():
    # Arrange
    alphabets = ["0123456789"]
    # Act
    bits = reference.entropy_bits(alphabets, 12)
    # Assert
    assert bits == pytest.approx(12 * math.log2(10))


def test_entropy_counts_only_passwords_with_every_class():
    # Arrange: two classes of one character each, length 2: "ab" and "ba".
    alphabets = ["a", "b"]
    # Act
    bits = reference.entropy_bits(alphabets, 2)
    # Assert
    assert bits == pytest.approx(1.0)


def test_default_entropy_is_just_under_length_times_log2_of_the_pool():
    # Arrange
    alphabets = reference.class_alphabets()
    # Act
    bits = reference.entropy_bits(alphabets, RULES["length"]["default"])
    # Assert
    assert 32 * math.log2(67) - 1 < bits < 32 * math.log2(67)
