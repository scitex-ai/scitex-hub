"""Host side of the SDK ``AppHeader`` "API" action (``data-stx-api-docs-url``).

The action appears only on a page whose app has operations, and links to the
section of its first operation (``/docs/api/<dist>/``). Every other page is
stamped with an EMPTY value, which the SDK reads as "no action": the button
never points to an empty page (rule API-P003). The URL comes from the
dispatcher (``public_app.services.api_catalog``), the same source as the
header's API list.
"""

from html import escape

API_DOCS_HEADER = "X-SciTeX-API-Docs-URL"


def stamp_module_docs_response(response, module):
    """Supply the docs URL of a module's page before the host mounts it."""
    from apps.infra.public_app.services import api_catalog

    response[API_DOCS_HEADER] = api_catalog.page_docs_url(module.get_url())
    return response


def inject_api_docs_metadata(request, response, *, modules=None):
    """Stamp ``data-stx-api-docs-url`` on the page's ``<body>``.

    No handler, package code, account data or endpoint is loaded/probed here.
    Fragments, streams, encoded bodies and non-HTML responses are unchanged.
    ``modules`` is accepted for compatibility; the page's app is resolved by
    the dispatcher.
    """
    if getattr(response, "streaming", False) or response.status_code != 200:
        return
    if (
        response.get("Content-Encoding")
        or "text/html" not in response.get("Content-Type", "").lower()
    ):
        return
    from apps.infra.public_app.services import api_catalog

    from .middleware_site_content_frame import _body_open_tag

    href = api_catalog.page_docs_url(request.path, getattr(request, "user", None))
    body = response.content.decode(response.charset or "utf-8")
    tag = _body_open_tag(body)
    if tag is None or "data-stx-api-docs-url" in tag.group():
        return
    body = (
        body[: tag.end() - 1]
        + ' data-stx-api-docs-url="'
        + escape(href, quote=True)
        + '">'
        + body[tag.end() :]
    )
    response.content = body.encode(response.charset or "utf-8")
    if response.get("Content-Length") is not None:
        response["Content-Length"] = str(len(response.content))
    if response.get("ETag") is not None:
        del response["ETag"]
