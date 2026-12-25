"""Sentences about the title and the authors of the paper."""

from __future__ import annotations

from django.utils.translation import gettext as _

from .words import joined, plain


def ask(left: list[str]) -> str:
    """After a PDF whose title or authors are still the sample."""
    if left == ["title"]:
        return _(
            "The title is still the sample. Tell me yours: “The title is …”"
        )
    if left == ["authors"]:
        return _(
            "The authors are still the sample. Tell me yours: “The authors are … "
            "(institution), … (institution)”"
        )
    return _(
        "Title and authors are still the sample. Tell me yours: “The title is …. The "
        "authors are … (institution), … (institution)”"
    )


def front_set(front, refused: list[str], left: list[str]) -> str:
    """What stands on the first page now, and what is still open."""
    lines = []
    if front.title and not any("title" in name for name in refused):
        lines.append(_("The title is now “%(title)s”.") % {"title": plain(front.title)})
    if front.authors and not any("authors" in name for name in refused):
        people = _(", ").join(
            _("%(name)s (%(place)s)")
            % {"name": plain(a.name), "place": plain(a.affiliation)}
            if a.affiliation
            else plain(a.name)
            for a in front.authors
        )
        lines.append(_("The authors are now: %(people)s.") % {"people": people})
        if not all(a.affiliation for a in front.authors):
            lines.append(
                _(
                    "An institution is missing. Write it in brackets behind the name "
                    "and send the authors again."
                )
            )
    if refused:
        lines.append(
            _(
                "I did not change %(files)s: it has commands of your own, which I "
                "might destroy. You can change it in the Writer."
            )
            % {"files": _(", ").join(plain(name) for name in refused)}
        )
    if lines and not refused:
        lines.append(_("To take it back, write: “Put it back.”"))
    if left:
        lines.append(ask(left))
    return joined(lines)


def no_japanese() -> str:
    return _(
        "The paper cannot be set in Japanese on this site yet, so I did not change "
        "title and authors. Please write them in English letters."
    )


def not_written() -> str:
    return _("Title and authors could not be written. Please send it once more.")


# EOF
