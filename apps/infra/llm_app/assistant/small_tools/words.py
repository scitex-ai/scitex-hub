"""What the person reads after one of the four steps, in plain words.

The sentences are written here and filled from the step's result, not by the
model: a small model left out numbers, confirmed ones it had never read and
named buttons that do not exist. Called inside the user's language.
"""

from __future__ import annotations

import re

from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop, ngettext

from .origin import NOT_SUPPORTED, SUPPORTED
from .paper import can_be_japanese
from .results_paragraph import EFFECTS, RANK_TESTS

_MARKDOWN = re.compile(r"([\\`*_\[\]<>|#])")

#: scitex-stats' names of the tests, and what a reader calls them.
TESTS = {
    "ttest_welch": gettext_noop("Welch's t-test"),
    "ttest_ind": gettext_noop("Student's t-test"),
    "ttest_rel": gettext_noop("paired t-test"),
    "mannwhitneyu": gettext_noop("Mann-Whitney U test"),
    "brunner_munzel": gettext_noop("Brunner-Munzel test"),
    "wilcoxon": gettext_noop("Wilcoxon signed-rank test"),
    "welch_anova": gettext_noop("Welch's analysis of variance"),
    "anova": gettext_noop("analysis of variance"),
    "anova_rm": gettext_noop("repeated-measures analysis of variance"),
    "kruskal": gettext_noop("Kruskal-Wallis test"),
    "friedman": gettext_noop("Friedman test"),
}


def plain(text) -> str:
    """A name from the person's file, so that it shows as it is written."""
    return _MARKDOWN.sub(r"\\\1", " ".join(str(text).split()))[:120]


def joined(sentences) -> str:
    """Sentences one after the other: with a space, except after a Japanese one."""
    text = ""
    for sentence in sentences:
        if sentence:
            text += sentence if not text or text.endswith("。") else f" {sentence}"
    return text


def listed(names) -> str:
    return _(", ").join(plain(n) for n in names)


def test_text(test: dict) -> str:
    """``t(36.66) = 3.83, p < .001, d = 1.21``, from the rounded result."""
    df = test.get("df")
    inside = ""
    if isinstance(df, list):
        inside = f"({', '.join(str(v) for v in df)})"
    elif df is not None:
        inside = f"({df})"
    parts = [
        f"{test.get('symbol') or 'T'}{inside} = {test['statistic']}",
        f"p {test['p_text']}",
    ]
    known = str(test.get("effect_name") or "").lower() in EFFECTS
    if known and test.get("effect_size") is not None:
        name = test["effect_name"]
        parts.append(f"{name} = {test['effect_size']}")
    return ", ".join(parts)


def compared(done: dict, link) -> str:
    """The answer of a finished comparison; *link* makes a link to a file."""
    result = done["result"]
    groups = result["groups"]
    lines = [
        _("I compared “%(measure)s” between the %(count)d groups of %(table)s.")
        % {
            "measure": plain(result.get("value") or _("the values")),
            "count": len(groups),
            "table": link(result["table"]),
        },
        "",
    ]
    line = _("- %(name)s: n = %(n)s, mean %(mean)s (standard deviation %(sd)s)")
    if result["test"]["id"] in RANK_TESTS:
        line = _("- %(name)s: n = %(n)s, median %(median)s (mean %(mean)s)")
    for g in groups:
        lines.append(line % {**g, "name": plain(g["name"])})
    lines += ["", _finding(result), "", _design(result), ""]
    lines.append(
        _("Files made: the figure %(figure)s and the results %(results)s.")
        % {"figure": link(done["figure"]), "results": link(done["results"])}
    )
    if not done.get("registered"):
        lines.append(
            _(
                "The numbers could not be registered in this project, so I cannot "
                "put them into the paper or show later where they come from."
            )
        )
    else:
        lines += ["", _("Next you can write: “Write the results into the paper.”")]
    return "\n".join(lines)


def _finding(result: dict) -> str:
    groups, test = result["groups"], result["test"]
    facts = {
        "test": _(TESTS.get(test["id"], test["name"])),
        "numbers": test_text(test),
    }
    if test["id"] in RANK_TESTS:
        first = _("The values are not evenly spread, so I compared their ranks.")
    elif len(groups) == 2 and result.get("difference"):
        facts["name"] = plain(groups[1]["name"])
        facts["other"] = plain(groups[0]["name"])
        facts["size"] = abs(result["difference"])
        if result["difference"] > 0:
            first = _("The mean of %(name)s is %(size)s higher than that of %(other)s.")
        else:
            first = _("The mean of %(name)s is %(size)s lower than that of %(other)s.")
        first = first % facts
    elif len(groups) == 2:
        first = _("The two means are equal.")
    else:
        first = ""
    if test["significant"]:
        second = _(
            "The difference is statistically significant (%(test)s: %(numbers)s)."
        )
    else:
        second = _(
            "The difference is not statistically significant (%(test)s: %(numbers)s). "
            "This does not show that the groups are equal."
        )
    third = ""
    if test["significant"] and len(groups) > 2:
        third = _(
            "So the groups are not all equal. Which ones differ from each other was "
            "not tested."
        )
    return joined((first, second % facts, third))


def _design(result: dict) -> str:
    if result.get("paired"):
        said = _("I took the values as repeated measurements of the same people.")
        if not result.get("paired_by"):
            order = _(
                "The table has no column that names the people, so I matched the "
                "rows by their order in each group. Please check that this is right."
            )
            said = joined((said, order))
        return said
    return _(
        "I took the groups as different people. If the same people were measured "
        "in each group, write: “Compare again, they are the same people.”"
    )


def cannot_compare(asked: dict, table: str) -> str:
    """Why nothing was calculated, and the one thing to say next."""
    reason = asked.get("reason")
    shown = plain(table)
    columns = listed(asked.get("columns") or [])
    if reason == "group_column":
        return _(
            "I have not calculated anything yet: which column of %(table)s says the "
            "group? The columns are: %(columns)s."
        ) % {"table": shown, "columns": columns}
    if reason == "value_column":
        return _(
            "I have not calculated anything yet: which column of %(table)s should I "
            "compare? The columns are: %(columns)s."
        ) % {"table": shown, "columns": columns}
    if reason == "no_column":
        return _(
            "%(table)s has no column “%(column)s”. The columns are: %(columns)s."
        ) % {"table": shown, "column": plain(asked.get("column")), "columns": columns}
    if reason == "not_numbers":
        return _(
            "The column “%(column)s” of %(table)s holds no numbers to compare."
        ) % {
            "table": shown,
            "column": plain(asked.get("column")),
        }
    if reason == "too_few":
        return _(
            "I have not calculated anything: each group of %(table)s needs at least "
            "two values."
        ) % {"table": shown}
    if reason == "too_long":
        return _("%(table)s is too long for this step (more than %(most)s rows).") % {
            "table": shown,
            "most": asked.get("most"),
        }
    if reason == "encoding":
        return _(
            "%(table)s cannot be read as text. Save it in Excel as “CSV UTF-8” and "
            "add it again."
        ) % {"table": shown}
    return _(
        "I could not find two or more groups to compare in %(table)s. Tell me which "
        "column says the group and which one holds the numbers."
    ) % {"table": shown}


def no_table(tables: list[str]) -> str:
    if tables:
        return _("Which table do you mean? This project has: %(tables)s.") % {
            "tables": listed(tables[:10])
        }
    return _(
        "This project has no table yet. Add your CSV or Excel file with the paper "
        "clip and send your question again."
    )


def failed_step() -> str:
    return _(
        "The calculation stopped before it was finished, so there is no result. "
        "Nothing was written into the paper. Please send the question once more."
    )


def renamed(wish, figure: str, unfinished: bool) -> str:
    """What is called otherwise from now on; "" when only the language changed."""
    lines = [
        _("I call “%(name)s” “%(to)s” from now on.")
        % {"name": plain(name), "to": plain(to)}
        for name, to in wish.names.items()
    ]
    if wish.names:
        lines.append(_("Your data file is unchanged."))
    if figure:
        lines.append(_("I drew the figure again: %(figure)s.") % {"figure": figure})
    if unfinished:
        lines.append(
            _("The figure or the paper could not be changed yet. Please ask once more.")
        )
    if wish.refused:
        lines.append(_no_number(wish.refused))
    return joined(lines)


def _no_number(names) -> str:
    return _(
        "I did not take %(names)s: a new name may not bring a number into the paper "
        "that was not calculated."
    ) % {"names": listed(names)}


def no_names(refused) -> str:
    if refused:
        return _no_number(refused)
    return _(
        "Which name should I change? Write the name in the table and the new one, "
        "for example: “Write rt_ms as reaction time (ms).”"
    )


def no_japanese() -> str:
    return _(
        "The paper cannot be set in Japanese on this site yet. The paragraph stays "
        "in English."
    )


def language_kept(language: str) -> str:
    if language == "ja":
        return _("I write the paper in Japanese from now on.")
    return _("I write the paper in English from now on.")


def written(done: dict, link, message_numbers=()) -> str:
    """What stands in the paper now, word by word, and how to take it out."""
    first = _("I wrote this paragraph into the Results of the paper (%(file)s):")
    if not done.get("changed", True):
        first = _(
            "I changed nothing: the paragraph in the Results of the paper (%(file)s) "
            "is already this one. I can change its language and the names of columns "
            "and groups; other wording you can change in the Writer."
        )
    wished = done.get("asked_language")
    if wished and wished != done.get("language"):
        first = joined((no_japanese(), first))
    lines = [
        first % {"file": link(done["file"])},
        "",
        "> " + readable(done["text"]),
        "",
        _("Every number in it was calculated in this project and is registered."),
    ]
    if done.get("words"):
        pairs = _(", ").join(
            f"{plain(name)} = {plain(word)}" for name, word in done["words"].items()
        )
        lines.append(
            _(
                "The paragraph is in English, so I used these words: %(words)s. "
                "Tell me if one is wrong."
            )
            % {"words": pairs}
        )
    other = [n for n in message_numbers if n not in done["values"]]
    if other:
        lines.append(
            _(
                "These numbers of your message are not in the calculation, so I did "
                "not write them: %(numbers)s."
            )
            % {"numbers": listed(other)}
        )
    if done.get("language") == "ja":
        other_way = _("For English, write: “The paragraph in English, please.”")
    else:
        other_way = _("For Japanese, write: “The paragraph in Japanese, please.”")
        if not can_be_japanese():
            other_way = ""
    lines += [
        "",
        other_way,
        "",
        _("To take it out, write: “Remove the paragraph from the paper.”"),
        "",
        _("Next you can write: “Show me the PDF.”"),
    ]
    return "\n".join(lines)


def written_given(done: dict, link) -> str:
    return "\n".join(
        [
            _("I wrote your sentence into the Results of the paper (%(file)s):")
            % {"file": link(done["file"])},
            "",
            "> " + readable(done["text"]),
            "",
            _(
                "The numbers are yours: I have not calculated or checked them, and the "
                "paper says so. With the table I can calculate them."
            ),
        ]
    )


def cannot_write(reason: str) -> str:
    texts = {
        "no_store": _(
            "I did not change the paper: the numbers of this project cannot be "
            "registered at the moment, and I write only registered numbers."
        ),
        "not_registered": _(
            "I did not change the paper: a number for the paragraph is not "
            "registered. Write “Compare the groups again”, then ask again."
        ),
        "number": _(
            "I did not change the paper: I write only numbers that were calculated "
            "here. Add the table with the paper clip and write “Compare the groups”."
        ),
        "no_paper": _(
            "The paper of this project could not be made just now, so I wrote "
            "nothing. Your calculation is kept. Please try again in a few minutes."
        ),
        "link": _(
            "I did not change the paper: a file of it is a link to another place."
        ),
    }
    return texts.get(reason) or texts["number"]


def removed(was_there: bool) -> str:
    if was_there:
        return _(
            "I took the paragraph out of the paper. The results and the figure stay. "
            "To bring it back, write: “Put it back.”"
        )
    return _("The paper holds no paragraph written by me, so nothing was changed.")


def put_back(done: dict, link) -> str:
    if not done["texts"]:
        return _(
            "The paper is as it was before the last change: without my paragraph. To "
            "bring it back, write: “Put it back.”"
        )
    lines = [
        _("The paper is as it was before the last change (%(file)s):")
        % {"file": link(done["file"])}
    ]
    for text in done["texts"]:
        lines += ["", "> " + readable(text)]
    return "\n".join(lines)


def nothing_to_undo() -> str:
    return _("There is no change of the paper that I could undo.")


def readable(latex: str) -> str:
    """The paragraph as a reader sees it, without its LaTeX signs."""
    text = re.sub(r"Figure~\\ref\{[^}]*\}", "The figure", latex)
    text = re.sub(r"図~\\ref\{[^}]*\}", "図", text)
    text = text.replace("$", "").replace("--", "-").replace("~", " ")
    text = re.sub(r"\\([&%#_{}])", r"\1", text)
    return (
        plain(text).replace("\\-", "-")
        if len(text) <= 120
        else _MARKDOWN.sub(r"\\\1", text)
    )


def pdf_ready(link_text: str, pages: int | None) -> str:
    if pages:
        size = ngettext("%(count)d page", "%(count)d pages", pages) % {"count": pages}
        return _("The PDF is ready (%(size)s): %(link)s") % {
            "size": size,
            "link": link_text,
        }
    return _("The PDF is ready: %(link)s") % {"link": link_text}


def pdf_failed(reason: str) -> str:
    if reason:
        return _(
            "No PDF was made. The first error was: %(reason)s. Your text is unchanged."
        ) % {"reason": plain(reason).rstrip(".")}
    return _("No PDF was made, and the program gave no reason. Your text is unchanged.")


def pdf_running() -> str:
    return _(
        "The PDF is still being made. Ask for it again in a minute; nothing is lost."
    )


def origin_of(number: str, answer: dict, root: str = "") -> str:
    """Clew's answer in words; "not known" and nothing else when it knows none."""
    matches = [m for m in answer.get("matches") or [] if isinstance(m, dict)]
    if not answer.get("known") or not matches:
        return _("It is not known where %(number)s comes from.") % {
            "number": plain(number)
        }
    lines = []
    if len(matches) > 1:
        lines += [
            _("%(number)s is registered in %(count)d places:")
            % {"number": plain(number), "count": len(matches)},
            "",
        ]
    for match in matches:
        lines.append(_match(number, match, root, many=len(matches) > 1))
    return "\n".join(lines)


def _said(value, root: str) -> str:
    """A value of Clew's answer as text, without the server's own path."""
    while isinstance(value, dict):  # {"value": {"pointer": "/groups/1/mean"}}
        value = next((v for v in value.values() if v not in (None, "")), None)
    text = "" if value is None else str(value)
    if root:
        text = text.replace(root.rstrip("/") + "/", "")
    return plain(text)


def _match(number: str, match: dict, root: str, *, many: bool) -> str:
    source = match.get("source") if isinstance(match.get("source"), dict) else {}
    location = match.get("location") if isinstance(match.get("location"), dict) else {}
    file = _said(source.get("file"), root) or _("a file that was not recorded")
    if place := _said(source.get("locator"), root):
        file = f"{file} ({place})"
    lines = [
        _("%(number)s is registered from the file %(source)s.")
        % {"number": plain(number), "source": file}
    ]
    if script := _said(match.get("script"), root):
        lines.append(
            _("It was calculated by the script %(script)s.") % {"script": script}
        )
    if run := _said(match.get("run"), root):
        lines.append(_("Record of the run: %(run)s.") % {"run": run})
    where = _said(location.get("label"), root)
    if where and not where.startswith("claims.json"):  # not in a text yet
        lines.append(_("In your text it stands at %(place)s.") % {"place": where})
    lines.append(_verdict(match, source, root))
    return ("- " if many else "") + joined(lines)


def _verdict(match: dict, source: dict, root: str) -> str:
    """What Clew's check says now, with its reason; both facts for a wrong number."""
    state, reason = str(match.get("state") or ""), _said(match.get("reason"), root)
    if state == SUPPORTED:
        return _("Checked now: the number agrees with that file.")
    if state == NOT_SUPPORTED:
        text = _("But it does not match that file.")
        found = _said(source.get("value"), root)
        if found:
            text = joined((text, _("The file says %(value)s.") % {"value": found}))
    else:
        text = _("The check could not confirm it.")
    return joined((text, reason))


# EOF
