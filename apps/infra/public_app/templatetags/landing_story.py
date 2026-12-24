"""``{% story_shot "wide" "dark" as url %}``: the real screen in the page's language."""

from django import template
from django.templatetags.static import static
from django.utils.translation import get_language

register = template.Library()


@register.simple_tag
def story_shot(size: str, theme: str, screen: str = "example") -> str:
    """The screen of the example paper, or ("changed") the same after a change in its source table."""
    language = "ja" if (get_language() or "").startswith("ja") else "en"
    return static(
        f"public_app/images/landing-story/{screen}-{size}-{theme}-{language}.webp"
    )


# EOF
