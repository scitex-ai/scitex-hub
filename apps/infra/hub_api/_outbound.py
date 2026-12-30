"""An answer about a project names places inside the project only.

A claim check quotes what a run recorded, absolute places included. The
package makes the project's own paths relative; a place that is still absolute
after that lies outside the project and means nothing to the caller, so this
host leaves it out of the answer, whatever version of the package wrote it. So
is the web address of a machine inside this service.

:func:`shown` is applied to the answers of :data:`PACKAGES`, over REST
(:func:`guarded`) and over MCP (:mod:`._hosted_mcp`).
"""

from __future__ import annotations

import functools
import json
import re
from urllib.parse import urlsplit

from ._common import is_internal_host

#: API packages whose answers quote what a run recorded.
PACKAGES = frozenset({"clew"})
#: What stands where a place was.
ELSEWHERE = "a place outside the project"

#: ``file:`` addresses, quoted absolute paths (which may hold spaces) and bare
#: ones of two parts or more. A path inside a word or a web address is not one.
_PLACE = re.compile(
    r"""file:/[^\s'"),;\]]*"""
    r"""|(?P<quote>['"])/[^'"/]+/[^'"]*(?P=quote)"""
    r"""|(?<![\w.~:/%-])/[^\s/'"(),;\[\]]+/[^\s'"(),;\[\]]*"""
)
#: A web address; one of a machine only this host's network reaches (its Git
#: service, say) opens nothing for the caller.
_ADDRESS = re.compile(r"""https?://[^\s'"<>),;\]]+""")
INSIDE = "an address inside this service"

#: Where in a JSON or YAML file a value sits (RFC 6901): looks like a path.
_POINTER = re.compile(r"\bpointer\s+$")
_POINTER_KEYS = frozenset({"pointer"})


def _is_inner(address: str) -> bool:
    try:
        return is_internal_host(urlsplit(address).hostname)
    except ValueError:
        return True


def _reachable(found: re.Match) -> str:
    return INSIDE if _is_inner(found.group(0)) else found.group(0)


def _text(text: str) -> str | None:
    if _ADDRESS.fullmatch(text) and _is_inner(text):
        return None  # a field that is this address and nothing else

    def replace(found: re.Match) -> str:
        if _POINTER.search(text[: found.start()]):
            return found.group(0)
        return ELSEWHERE

    return _PLACE.sub(replace, _ADDRESS.sub(_reachable, text))


def without_places(value):
    """*value* (JSON data) with every absolute place in its texts taken out."""
    if isinstance(value, str):
        return _text(value)
    if isinstance(value, dict):
        return {
            key: item if key in _POINTER_KEYS else without_places(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [without_places(item) for item in value]
    return value


def _of_another(body) -> bool:
    """A problem the host itself answers (no key, no scope); it names pages."""
    return (
        isinstance(body, dict)
        and {"code", "type", "status"} <= set(body)
        and str(body["code"]).partition(".")[0] not in PACKAGES
    )


def shown(body):
    """The JSON *body* of an operation of :data:`PACKAGES`, as it goes out."""
    return body if _of_another(body) else without_places(body)


def guarded(pattern):
    """The URL *pattern* of an operation, its JSON answers without places."""
    view = pattern.callback

    @functools.wraps(view)
    def answer(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        if "json" in response.get("Content-Type", "") and response.content:
            body = shown(json.loads(response.content))
            response.content = json.dumps(body).encode()
        return response

    pattern.callback = answer
    return pattern


__all__ = ["ELSEWHERE", "PACKAGES", "guarded", "shown", "without_places"]


# EOF
