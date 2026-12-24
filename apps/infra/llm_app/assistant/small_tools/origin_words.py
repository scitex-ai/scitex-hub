"""Where a number comes from, in sentences (scitex-clew's answer, :mod:`.origin`)."""

from __future__ import annotations

from django.utils.translation import gettext as _

from .origin import NOT_SUPPORTED, SUPPORTED
from .words import joined, plain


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
