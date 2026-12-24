"""``{% grade_levels_json %}``: the levels of material grades, once per page.

The browser holds no list of its own: the file tree's Grade menu and badges and
the chat pane read this one (``static/shared/ts/utils/grade-levels.ts``).
"""

from __future__ import annotations

from django import template
from django.utils.html import json_script
from django.utils.translation import get_language, gettext

from apps.infra.project_app.services import grades

register = template.Library()


def page_levels() -> dict:
    """The levels in force, with the names and sentences in the page's language."""
    language = get_language()
    return {
        "levels": [
            {"id": level.id, "step": level.level, "name": level.name(language)}
            for level in grades.levels()
        ],
        "unmarked": grades.unmarked(),
        # "title" is the name as a sentence starts with it.
        "texts": {
            "fileLowest": gettext("%(title)s: any AI may receive it"),
            "folderLowest": gettext("%(title)s: everything inside is %(name)s"),
            "file": gettext(
                "%(title)s: only an AI cleared for %(name)s material receives it"
            ),
            "folder": gettext(
                "The highest grade inside is %(name)s. What counts is the grade of each file."
            ),
            "clearance": gettext("receives materials graded up to %(name)s"),
            # Beside an AI's name. The bare level read as "my chat is public".
            "tagLowest": gettext("may get %(name)s files only"),
            "tag": gettext("may get files up to %(name)s"),
        },
    }


@register.simple_tag
def grade_levels_json():
    return json_script(page_levels(), "stx-grade-levels")
