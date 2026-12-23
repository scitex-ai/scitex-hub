"""``{% demo_link as demo %}``: where a "see the demo" button leads, and its text.

``/demo/`` shows the public example paper only while the deployment has one
(``views.guided_demo.visible_showcase``); without it the visitor would land on
the video list. A button must not promise a paper that is not there, so every
page that links to the demo takes both the address and the words from here.
"""

from django import template
from django.urls import reverse
from django.utils.translation import gettext as _

register = template.Library()


@register.simple_tag
def demo_link():
    from apps.infra.public_app.views.guided_demo import visible_showcase

    if visible_showcase() is None:
        return {"url": reverse("public_app:demos"), "text": _("Watch the demo videos")}
    return {
        "url": reverse("public_app:demo"),
        "text": _("See a finished paper verify itself"),
    }


# EOF
