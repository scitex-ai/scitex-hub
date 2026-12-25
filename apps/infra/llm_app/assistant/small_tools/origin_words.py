"""Where a number comes from, in sentences (scitex-clew's answer, :mod:`.origin`).

First what the number is, in words a person knows: his table, the group, the rows.
That is read from the place the claim points at in the results file. The paths, the
script and the record stand below, for whoever wants to check.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import PurePosixPath
from zoneinfo import ZoneInfo

from django.utils.translation import gettext as _

from .origin import NOT_SUPPORTED, SUPPORTED
from .words import joined, plain


def origin_of(
    number: str, answer: dict, root: str = "", results=(), zone="", paper=""
) -> str:
    """Clew's answer in words; "not known" and nothing else when it knows none.

    *results*: the comparisons of the project; *zone*: the person's time zone;
    *paper*: the address of the project's Live Paper.
    """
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
        said = _match(number, match, root, _meaning(match, results), paper)
        lines.append(f"- {said}" if len(matches) > 1 else said)
    details = _details(matches[0], root, zone)
    if len(matches) == 1 and details:
        lines += ["", details]
    return "\n".join(lines)


def _said(value, root: str) -> str:
    """A value of Clew's answer as text, without the server's own path."""
    while isinstance(value, dict):  # {"value": {"pointer": "/groups/1/mean"}}
        value = next((v for v in value.values() if v not in (None, "")), None)
    text = "" if value is None else str(value)
    if root:
        text = text.replace(root.rstrip("/") + "/", "")
    return plain(text)


def _source(match: dict) -> dict:
    return match["source"] if isinstance(match.get("source"), dict) else {}


# ------------------------------------------------------- what the number is

_GROUP = re.compile(r"^/groups/(\d+)/(n|mean|sd|median)$")


def _pointer(match: dict) -> str:
    value = _source(match).get("locator")
    while isinstance(value, dict):
        value = next((v for v in value.values() if v not in (None, "")), None)
    return str(value or "")


def _meaning(match: dict, results) -> str:
    """「あなたの表 hannou.csv の「sleep_loss」20 行の平均」; "" when it is no number
    of a comparison made here."""
    stem = PurePosixPath(str(_source(match).get("file") or "")).stem
    result = next((r["result"] for r in results if r["name"] == stem), None)
    if result is None:
        return ""
    pointer, facts = (
        _pointer(match),
        {
            "table": plain(PurePosixPath(result.get("table") or "").name),
            "value": plain(result.get("value") or _("the values")),
        },
    )
    if found := _GROUP.match(pointer):
        groups = result["groups"]
        if int(found[1]) >= len(groups):
            return ""
        group = groups[int(found[1])]
        facts |= {"group": plain(group["name"]), "n": group["n"]}
        return {
            "n": _("the number of rows of “%(group)s” in your table %(table)s"),
            "mean": _(
                "the mean of “%(value)s” over the %(n)s rows of “%(group)s” in your "
                "table %(table)s"
            ),
            "sd": _(
                "the standard deviation of “%(value)s” over the %(n)s rows of "
                "“%(group)s” in your table %(table)s"
            ),
            "median": _(
                "the median of “%(value)s” over the %(n)s rows of “%(group)s” in your "
                "table %(table)s"
            ),
        }[found[2]] % facts
    names = [plain(g["name"]) for g in result["groups"]]
    facts |= {"groups": _(" and ").join(names)}
    texts = {
        "/difference": _(
            "the difference between the means of %(groups)s in your table %(table)s"
        ),
        "/test/statistic": _(
            "the test's statistic for %(groups)s in your table %(table)s"
        ),
        "/test/p": _("the p value for %(groups)s in your table %(table)s"),
        "/test/effect_size": _(
            "the size of the effect between %(groups)s in your table %(table)s"
        ),
        "/rows/read": _("the number of rows of your table %(table)s"),
        "/rows_left_out": _(
            "the number of rows without a usable value in your table %(table)s"
        ),
    }
    texts["/difference_size"] = texts["/difference"]
    if pointer.startswith("/test/df"):
        return (
            _("the degrees of freedom of the test for %(groups)s in %(table)s") % facts
        )
    return texts[pointer] % facts if pointer in texts else ""


def _match(number: str, match: dict, root: str, meaning: str, paper: str) -> str:
    source = _source(match)
    if meaning:
        first = _("%(number)s is %(meaning)s.") % {
            "number": plain(number),
            "meaning": meaning,
        }
    else:
        file = _said(source.get("file"), root) or _("a file that was not recorded")
        first = _("%(number)s is registered from the file %(source)s.") % {
            "number": plain(number),
            "source": file,
        }
    lines = [first, _verdict(match, source, root)]
    claim = str(match.get("claim_id") or "")
    if paper and re.fullmatch(r"[A-Za-z0-9_.-]+", claim) and _in_text(match, root):
        lines.append(
            _("[See it in the paper](%(link)s).") % {"link": f"{paper}#claim-{claim}"}
        )
    return joined(lines)


def _verdict(match: dict, source: dict, root: str) -> str:
    """What Clew's check says now, with its reason; both facts for a wrong number."""
    state, reason = str(match.get("state") or ""), _said(match.get("reason"), root)
    if state == SUPPORTED:
        return _("Checked now: it agrees with the calculated result.")
    if state == NOT_SUPPORTED:
        text = _("But it does not agree with the calculated result.")
        found = _said(source.get("value"), root)
        if found:
            text = joined((text, _("The result says %(value)s.") % {"value": found}))
    else:
        text = _("The check could not confirm it.")
    return joined((text, reason))


# -------------------------------------------------------------- for checking


def _in_text(match: dict, root: str) -> str:
    location = match.get("location") if isinstance(match.get("location"), dict) else {}
    where = _said(location.get("label"), root)
    return "" if where.startswith("claims.json") else where


#: scitex-session's name of a run: 2026Y-12M-24D-16h28m26s_G2HY, in UTC here.
_RUN = re.compile(r"(\d{4})Y-(\d\d)M-(\d\d)D-(\d\d)h(\d\d)m(\d\d)s")


def _when(run: str, zone: str) -> str:
    """The run's moment on the person's clock; "" without his time zone."""
    found = _RUN.search(run)
    if not found or not zone:
        return ""
    try:
        here = ZoneInfo(zone)
    except (KeyError, ValueError, OSError):
        return ""
    moment = datetime(*(int(part) for part in found.groups()), tzinfo=timezone.utc)
    return moment.astimezone(here).strftime("%Y-%m-%d %H:%M")


def _details(match: dict, root: str, zone: str) -> str:
    source = _source(match)
    lines = []
    file = _said(source.get("file"), root)
    if file:
        place = _pointer(match)
        lines.append(
            _("- results file: %(file)s") % {"file": file}
            + (f" ({plain(place)})" if place else "")
        )
    if script := _said(match.get("script"), root):
        lines.append(_("- script: %(script)s") % {"script": script})
    run = str(match.get("run") or "")
    if moment := _when(run, zone):
        lines.append(_("- calculated: %(when)s") % {"when": moment})
    if run:
        lines.append(_("- record: %(run)s") % {"run": plain(run)})
    if where := _in_text(match, root):
        lines.append(_("- in your text: %(place)s") % {"place": where})
    return "\n".join([_("For checking:"), *lines]) if lines else ""


# EOF
