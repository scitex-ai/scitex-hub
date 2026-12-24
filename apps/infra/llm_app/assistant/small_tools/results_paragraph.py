"""A results paragraph written from registered claims, and its place in a section.

No number in the paragraph comes from anywhere but the claims handed in: a value
that is not registered stops the writing (:class:`NotRegistered`). The caller
gives the words for the groups and the measure; a word that brings a number of
its own is refused.

Nothing here knows the Hub: the module is meant to move into scitex-writer.
"""

from __future__ import annotations

import re

#: The stub text of the template's Results section.
PLACEHOLDER = re.compile(r"^Replace this with your results\..*\n?", re.MULTILINE)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_WORDS = re.compile(r"^[A-Za-z][A-Za-z0-9 '/-]{0,59}$")
#: The name of a group nobody has an English word for.
_SPARE = re.compile(r"^group \d+$")
#: What the paper says of a number the author gave and nobody calculated here.
AUTHOR_NOTE = "given by the author, not calculated"


class NotRegistered(LookupError):
    """A number the paragraph needs has no registered claim."""


class WordsMissing(ValueError):
    """Names the paper cannot print yet; ``names`` lists them."""

    def __init__(self, names):
        super().__init__(", ".join(names))
        self.names = list(names)


def escaped(text: str) -> str:
    """*text* as plain text in LaTeX."""
    out = []
    for c in text:
        if c == "\\":
            out.append(r"\textbackslash{}")
        elif c in "&%$#_{}":
            out.append("\\" + c)
        elif c in "~^":
            out.append("\\" + c + "{}")
        else:
            out.append(c)
    return "".join(out)


def names_in(result: dict) -> list[str]:
    """The names of a comparison that the paragraph prints."""
    names = [result.get("value") or "", *(g["name"] for g in result["groups"])]
    return list(dict.fromkeys(n for n in names if n))


def words_for(result: dict, given: dict) -> dict[str, str]:
    """An English word for each name: itself when it is one, else the one given.

    The manuscript template is typeset without Japanese fonts. A given word that
    holds a digit its original does not have would put a number into the paper
    that nobody calculated, so it counts as missing, except as "group 2".
    """
    words, missing = {}, []
    for name in names_in(result):
        word = " ".join(str(given.get(name) or "").split())
        if name.isascii():
            words[name] = (
                word if _WORDS.match(word) and _same_digits(word, name) else name
            )
        elif _WORDS.match(word) and (
            _same_digits(word, name) or _SPARE.match(word)
        ):
            words[name] = word
        else:
            missing.append(name)
    if missing:
        raise WordsMissing(missing)
    return words


def _same_digits(word: str, name: str) -> bool:
    return set(_NUMBER.findall(word)) <= set(_NUMBER.findall(name))


def _shown(value) -> str:
    if isinstance(value, float) and value.is_integer():
        return f"{value:.1f}"
    return str(value)


class _Values:
    """The registered values of one comparison, and which of them were used."""

    def __init__(self, slug: str, claims: dict):
        self.slug, self.claims, self.used = slug, claims, []

    def __call__(self, name: str) -> str:
        claim_id = f"{self.slug}_{name}"
        claim = self.claims.get(claim_id)
        value = (claim or {}).get("value")
        if not isinstance(value, dict) or "value" not in value:
            raise NotRegistered(claim_id)
        self.used.append(claim_id)
        return str(value.get("template") or _shown(value["value"]))

    def number(self, name: str):
        self(name)
        return self.claims[f"{self.slug}_{name}"]["value"]["value"]

    def has(self, name: str) -> bool:
        return f"{self.slug}_{name}" in self.claims


def _group(group: dict, values: _Values, words: dict, ranks: bool) -> str:
    key, name = group["id"], escaped(words[group["name"]])
    if ranks:
        return f"{name} ($n = {values(key + '_n')}$, $Mdn = {values(key + '_median')}$)"
    return (
        f"{name} ($n = {values(key + '_n')}$, "
        f"$M = {values(key + '_mean')}$, $SD = {values(key + '_sd')}$)"
    )


def _listed(parts: list[str]) -> str:
    if len(parts) == 2:
        return " and ".join(parts)
    return ", ".join(parts[:-1]) + ", and " + parts[-1]


#: scitex-stats' names of the effect sizes, and their signs in a text.
EFFECTS = {
    "cohen's d": "d",
    "cohen's d (paired)": "d_z",
    "rank-biserial correlation": "r",
}
#: Tests of ranks: a text gives the medians, not the means.
RANK_TESTS = frozenset(
    {"mannwhitneyu", "brunner_munzel", "wilcoxon", "kruskal", "friedman"}
)


def _test(test: dict, values: _Values) -> str:
    df = ""
    if values.has("df"):
        df = f"({values('df')})"
    elif values.has("df1") and values.has("df2"):
        df = f"({values('df1')}, {values('df2')})"
    symbol = re.sub(r"[^A-Za-z]", "", test.get("symbol") or "") or "T"
    text = f"${symbol}{df} = {values('statistic')}$, $p {values('p')}$"
    effect = EFFECTS.get((test.get("effect_name") or "").lower())
    if effect and values.has("effect"):
        text += f", ${effect} = {values('effect')}$"
    return text


def paragraph(
    slug: str, result: dict, claims: dict, words: dict, figure_label: str = ""
) -> tuple[str, list[str]]:
    """The paragraph (LaTeX) and the ids of the claims its numbers come from."""
    values = _Values(slug, claims)
    measure = escaped(words.get(result.get("value") or "", "")) or "the measure"
    test = result["test"]
    ranks = test.get("id") in RANK_TESTS
    # The engine that sets the paper knows no "–" outside its own ligature.
    test_name = escaped(test["name"].replace("’", "'")).replace("–", "--")
    groups = result["groups"]
    described = _listed([_group(g, values, words, ranks) for g in groups])
    design = "the same participants in" if result.get("paired") else "the groups"
    first = measure[0].upper() + measure[1:]
    sentences = [f"{first} was compared between {design} {described} with {test_name}."]
    test_text = _test(test, values)
    significant = float(values.number("p")) < 0.05
    if len(groups) == 2 and values.has("difference") and not ranks:
        difference = float(values.number("difference"))
        size = values("difference").lstrip("-")
        names = [escaped(words[g["name"]]) for g in groups]
        way = "higher" if difference > 0 else "lower"
        found = f"The mean of {names[1]} was {size} {way} than that of {names[0]}"
        if difference == 0:
            found = f"The means of {names[0]} and {names[1]} were equal"
        judged = (
            "a statistically significant difference"
            if significant
            else "a difference that was not statistically significant"
        )
        sentences.append(f"{found}, {judged} ({test_text}).")
    else:
        judged = "differed" if significant else "did not differ"
        sentences.append(
            f"The groups {judged} statistically significantly ({test_text})."
        )
    if figure_label:
        sentences.append(f"Figure~\\ref{{{figure_label}}} shows the values.")
    return " ".join(sentences), list(dict.fromkeys(values.used))


def given_paragraph(text: str, message: str) -> str:
    """The author's own numbers as a paragraph, marked as his.

    Every number of *text* must stand in *message*, the author's own words;
    :class:`NotRegistered` names the first that does not.
    """
    said = set(_NUMBER.findall(message))
    for number in _NUMBER.findall(text):
        if number not in said:
            raise NotRegistered(number)
    if not text.isascii():
        raise WordsMissing([text])
    return f"{escaped(' '.join(text.split()))} (Values {AUTHOR_NOTE}.)"


def _marks(name: str) -> tuple[str, str]:
    return f"% >>> results: {name}", f"% <<< results: {name}"


def block(name: str, text: str, claim_ids=()) -> str:
    """The paragraph between two comment lines, so that it can be found again."""
    start, end = _marks(name)
    source = (
        f"% numbers from the registered claims: {', '.join(claim_ids)}\n"
        if claim_ids
        else ""
    )
    return f"{start}\n{source}{text}\n{end}\n"


def without_block(section: str, name: str) -> str:
    """*section* without the paragraph *name*; unchanged when it has none."""
    start, end = _marks(name)
    pattern = re.escape(start) + r"\n.*?" + re.escape(end) + r"\n?"
    return re.sub(pattern, "", section, flags=re.DOTALL)


def with_block(section: str, name: str, text: str) -> str:
    """*section* with the paragraph *name*: replaced where it stands, else last.

    The template's stub sentence goes; nothing the author wrote does.
    """
    start, end = _marks(name)
    pattern = re.compile(
        re.escape(start) + r"\n.*?" + re.escape(end) + r"\n?", re.DOTALL
    )
    if pattern.search(section):
        return pattern.sub(lambda _found: text, section, count=1)
    section = PLACEHOLDER.sub("", section)
    head, eof, tail = section.partition("%%%% EOF")
    return f"{head.rstrip()}\n\n{text}\n{eof}{tail}"


# EOF
