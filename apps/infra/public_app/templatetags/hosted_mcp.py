"""``{% hosted_mcp_url %}``: the address an AI client connects to on this Hub.

An AI assistant gets the address with few tools and a search for the others; the
one that lists every tool is ``{% url 'api-mcp' %}``. ``/mcp`` is for the operators
of the deployment only. One place, so that no page names another
address or another deployment.
"""

from django import template
from django.urls import reverse

register = template.Library()


@register.simple_tag(takes_context=True)
def hosted_mcp_url(context) -> str:
    request = context.get("request")
    if request is not None:
        return request.build_absolute_uri(reverse("api-mcp-few"))
    from apps.infra.public_app.services.llms_txt import mcp_few_url

    return mcp_few_url()


# EOF
