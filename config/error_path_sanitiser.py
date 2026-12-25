"""Error answers never show absolute server paths to the browser.

Many views turn an exception into the answer body (``{"error": str(exc)}``),
and a failed file read names the file by its absolute path:
``/app/data/users/<user>/proj/<project>/figures/...``, a ``site-packages``
module, a checkout under ``/home``. Fixing each view would never be finished,
so this middleware cleans every error answer (status 400 and above) at the
response boundary instead:

* a path inside a user's project keeps only its part inside the project
  (``figures/plot_data/x.csv``), which is what the user knows it by;
* any other absolute server path keeps only its file name (``.../load.py``).

The full text is logged at WARNING, so the detail stays in the server logs.
Successful answers, streamed answers and links in HTML attributes are left
alone, and so is everything when a developer has asked for Django's technical
pages (``SCITEX_HUB_TECHNICAL_ERROR_PAGES=1`` with ``DEBUG`` on).
"""

from __future__ import annotations

import logging
import re

from django.conf import settings

from config.plain_error_pages import plain_pages_apply

logger = logging.getLogger(__name__)

# Top-level directories a server path starts with. Site routes never start
# with these and a second segment (``/apps/``, ``/static/``, ``/api/``), and
# a matched path also needs at least two segments below the root.
SERVER_ROOTS = (
    "app",
    "home",
    "root",
    "usr",
    "opt",
    "var",
    "srv",
    "tmp",
    "data",
    "mnt",
    "scratch",
    "etc",
    "proc",
    "nix",
    "Users",
    "workspace",
)

# Not after a word character, a slash, a dot, a colon or a tilde (part of a
# URL or a longer path), and not as the value of an HTML attribute (a link).
_PATH = re.compile(
    r"(?<![\w/.:~])(?<![=]\")(?<![=]')"
    r"/(?:" + "|".join(SERVER_ROOTS) + r")"
    r"(?:/[^\s\"'<>`,;|()\[\]{}]+){2,}"
)
_PROJECT_FILE = re.compile(r"/users/[^/]+/proj/([^/]+)(?:/(.*))?$")

SANITISED_TYPES = (
    "application/json",
    "application/problem+json",
    "text/html",
    "text/plain",
)
MAX_BODY_BYTES = 1024 * 1024


def _replacement(match: re.Match) -> str:
    server_path = match.group(0).rstrip(".")
    trailing = match.group(0)[len(server_path) :]
    project = _PROJECT_FILE.search(server_path)
    if project:
        inside = project.group(2)
        return (inside or project.group(1)) + trailing
    return ".../" + server_path.rsplit("/", 1)[-1] + trailing


def sanitise_text(text: str) -> str:
    """``text`` with every absolute server path shortened as described above."""
    return _PATH.sub(_replacement, text)


def _applies(response) -> bool:
    if response.status_code < 400 or response.streaming:
        return False
    if response.get("Content-Encoding"):
        return False
    content_type = response.get("Content-Type", "").split(";")[0].strip().lower()
    if content_type not in SANITISED_TYPES:
        return False
    if settings.DEBUG and not plain_pages_apply():
        return False  # a developer asked for the technical pages
    return len(response.content) <= MAX_BODY_BYTES


class ErrorPathSanitiserMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not _applies(response):
            return response
        charset = response.charset or "utf-8"
        try:
            body = response.content.decode(charset)
        except UnicodeDecodeError:
            return response
        cleaned = sanitise_text(body)
        if cleaned == body:
            return response
        logger.warning(
            "Removed server paths from a %s answer to %s %s: %s",
            response.status_code,
            request.method,
            request.path,
            body[:4000],
        )
        response.content = cleaned.encode(charset)
        if response.has_header("Content-Length"):
            response["Content-Length"] = str(len(response.content))
        return response
