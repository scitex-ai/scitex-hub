"""A results paragraph written from registered claims, and its place in a section.

No number in the paragraph comes from anywhere but the claims handed in: a value
that is not registered stops the writing (:class:`NotRegistered`). Each stands as
``\\vclaim{id}``, never as typed digits: scitex-writer prints the registered value
there, and a reader of the PDF opens its source by a press on it. The caller
gives the words for the groups and the measure; a word that brings a number of
its own is refused.

Nothing here knows the Hub: the module is meant to move into scitex-writer.
"""

from __future__ import annotations

import re

#: The stub text of the template's Results section.
PLACEHOLDER = re.compile(r"^Replace this with your results\..*\n?", re.MULTILINE)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_WORDS = re.compile(r"^[A-Za-z][A-Za-z0-9 ,.%°()/_'-]{0,79}$")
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


def words_for(result: dict, given: dict, language: str = "en") -> dict[str, str]:
    """A word for each name: the one given, else itself.

    In an English paragraph a name in another script needs one. A given word that
    holds a digit its original does not have would put a number into the paper
    that nobody calculated, so it counts as missing, except as "group 2".
    """
    words, missing = {}, []
    for name in names_in(result):
        word = " ".join(str(given.get(name) or "").split())
        if language == "ja":
            words[name] = word if word and same_digits(word, name) else name
        elif name.isascii():
            words[name] = (
                word if _WORDS.match(word) and same_digits(word, name) else name
            )
        elif _WORDS.match(word) and (
            same_digits(word, name) or _SPARE.match(word)
        ):
            words[name] = word
        else:
            missing.append(name)
    if missing:
        raise WordsMissing(missing)
    return words


def same_digits(word: str, name: str) -> bool:
    """Whether *word* holds no number that *name* does not have."""
    return set(_NUMBER.findall(word)) <= set(_NUMBER.findall(name))


def _shown(value) -> str:
    if isinstance(value, float) and value.is_integer():
        return f"{value:.1f}"
    return str(value)


_VCLAIM = re.compile(r"\\vclaim\{([^}]*)\}")


def as_read(text: str, claims: dict) -> str:
    """*text* with each ``\\vclaim`` as the value a reader sees there."""

    def value(match):
        stored = (claims.get(match[1]) or {}).get("value") or {}
        return str(stored.get("template") or _shown(stored.get("value")))

    return _VCLAIM.sub(value, text)


def typeset(value: dict) -> dict:
    """A claim's *value* so that it prints right outside math: a bare "<" is
    another sign in some fonts, and a minus becomes a hyphen."""
    text = str(value.get("template") or _shown(value.get("value")))
    if text[:1] not in "<>=-":
        return value
    return {**value, "template_nature": f"${text}$", "template_apa": f"${text}$"}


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
        return f"\\vclaim{{{claim_id}}}"

    def number(self, name: str):
        self(name)
        return self.claims[f"{self.slug}_{name}"]["value"]["value"]

    def has(self, name: str) -> bool:
        return f"{self.slug}_{name}" in self.claims


def _described(group: dict, values: _Values, ranks: bool) -> str:
    key = group["id"]
    if ranks:
        return f"$n$ = {values(key + '_n')}, $Mdn$ = {values(key + '_median')}"
    return (
        f"$n$ = {values(key + '_n')}, "
        f"$M$ = {values(key + '_mean')}, $SD$ = {values(key + '_sd')}"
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


def _difference(result: dict, values: _Values) -> tuple[float, str]:
    """The second mean minus the first, and its size as registered.

    The words say which is higher, so the size carries no sign. An older record
    that registered "-70.2" is to be made again.
    """
    if float(values.number("difference")) < 0:
        raise NotRegistered(f"{values.slug}_difference")
    return float(result["difference"]), values("difference")


def _test(test: dict, values: _Values) -> str:
    df = ""
    if values.has("df"):
        df = f"({values('df')})"
    elif values.has("df1") and values.has("df2"):
        df = f"({values('df1')}, {values('df2')})"
    symbol = re.sub(r"[^A-Za-z]", "", test.get("symbol") or "") or "T"
    text = f"${symbol}${df} = {values('statistic')}, $p$ {values('p')}"
    effect = EFFECTS.get((test.get("effect_name") or "").lower())
    if effect and values.has("effect"):
        text += f", ${effect}$ = {values('effect')}"
    return text


def paragraph(
    slug: str,
    result: dict,
    claims: dict,
    words: dict,
    figure_label: str = "",
    language: str = "en",
) -> tuple[str, list[str]]:
    """The paragraph (LaTeX) and the ids of the claims its numbers come from."""
    values = _Values(slug, claims)
    write = _japanese if language == "ja" else _english
    sentences = write(result, values, words, figure_label)
    joint = "" if language == "ja" else " "
    return joint.join(sentences), list(dict.fromkeys(values.used))


def _subject(name: str, words: dict) -> str:
    """What was compared, as the start of a sentence. A column's bare name starts
    none: "Rt_ms was compared" is no English."""
    word = words.get(name, "")
    if not word:
        return "The values were"
    if word == name:
        return f"The values of {escaped(name)} were"
    return f"{escaped(word[0].upper() + word[1:])} was"


def _english(result: dict, values: _Values, words: dict, figure_label: str) -> list:
    test = result["test"]
    ranks = test.get("id") in RANK_TESTS
    # The engine that sets the paper knows no "–" outside its own ligature.
    test_name = escaped(test["name"].replace("’", "'")).replace("–", "--")
    groups = result["groups"]
    described = _listed(
        [
            f"{escaped(words[g['name']])} ({_described(g, values, ranks)})"
            for g in groups
        ]
    )
    design = "the same participants in" if result.get("paired") else "the groups"
    subject = _subject(result.get("value") or "", words)
    sentences = [f"{subject} compared between {design} {described} with {test_name}."]
    test_text = _test(test, values)
    significant = float(values.number("p")) < 0.05
    if len(groups) == 2 and values.has("difference") and not ranks:
        difference, size = _difference(result, values)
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
    if values.has("rows_left_out"):
        left, read = values("rows_left_out"), values("rows_read")
        sentences.append(f"Rows without a usable value were left out ({left} of {read}).")
    if figure_label:
        sentences.append(f"Figure~\\ref{{{figure_label}}} shows the values.")
    return sentences


#: scitex-stats' tests, as a Japanese paper names them.
TESTS_JA = {
    "ttest_welch": "Welchの$t$検定",
    "ttest_ind": "Studentの$t$検定",
    "ttest_rel": "対応のある$t$検定",
    "mannwhitneyu": "Mann--Whitneyの$U$検定",
    "brunner_munzel": "Brunner--Munzel検定",
    "wilcoxon": "Wilcoxonの符号付順位検定",
    "welch_anova": "Welchの分散分析",
    "anova": "分散分析",
    "anova_rm": "反復測定分散分析",
    "kruskal": "Kruskal--Wallis検定",
    "friedman": "Friedman検定",
}


def _japanese(result: dict, values: _Values, words: dict, figure_label: str) -> list:
    test, groups = result["test"], result["groups"]
    ranks = test.get("id") in RANK_TESTS
    plain_name = escaped(test["name"].replace("’", "'")).replace("–", "--")
    test_name = TESTS_JA.get(test.get("id"), plain_name)
    names = [escaped(words[g["name"]]) for g in groups]
    described = "と".join(
        f"{name}（{_described(g, values, ranks)}）" for name, g in zip(names, groups)
    )
    measure = escaped(words.get(result.get("value") or "", "")) or "値"
    if words.get(result.get("value") or "") == result.get("value") and measure.isascii():
        measure = f"{measure} の値"
    design = "同じ参加者の" if result.get("paired") else ""
    sentences = [f"{measure}を、{design}{described}の間で{test_name}により比較した。"]
    test_text = _test(test, values)
    significant = float(values.number("p")) < 0.05
    if len(groups) == 2 and values.has("difference") and not ranks:
        difference, size = _difference(result, values)
        judged = "あった" if significant else "なかった"
        if difference == 0:
            found = f"{names[0]}と{names[1]}の平均は等しく"
            sentences.append(f"{found}、統計的に有意な差は{judged}（{test_text}）。")
        else:
            way = "高" if difference > 0 else "低"
            found = f"{names[1]}の平均は{names[0]}より{size}{way}"
            if significant:
                rest = "く、この差は統計的に有意であった"
            else:
                rest = "かったが、この差は統計的に有意ではなかった"
            sentences.append(f"{found}{rest}（{test_text}）。")
    else:
        judged = "差があった" if significant else "差はなかった"
        between = "条件" if result.get("paired") else "群"
        sentences.append(f"{between}の間に統計的に有意な{judged}（{test_text}）。")
    if values.has("rows_left_out"):
        left, read = values("rows_left_out"), values("rows_read")
        sentences.append(f"{read}行のうち、使える値のない{left}行は除いた。")
    if figure_label:
        sentences.append(f"図~\\ref{{{figure_label}}}に各値を示す。")
    return sentences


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


def blocks(section: str) -> dict[str, str]:
    """The paragraphs written here that stand in *section*, by name."""
    pattern = re.compile(
        r"% >>> results: ([^\n]+)\n.*?% <<< results: \1(?=\n|$)\n?", re.DOTALL
    )
    return {m[1]: m[0] for m in pattern.finditer(section)}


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
