"""``Cache-Control: no-store`` on every /api/v1/ answer.

An API answer can carry a value meant for one caller, once: a new token
(``hub.tokens.create``), a generated password (``hub.passwords.generate``), a
signed URL. scitex-sdk's serving layer sets no cache header, so a browser or
an intermediary was free to keep such an answer. This middleware closes that
for the whole /api/v1/ tree instead of per operation, so a future operation
is covered without anyone remembering to opt in.

An answer that already states its own ``Cache-Control`` is left as it is.
"""

from __future__ import annotations

API_PREFIX = "/api/v1/"


class ApiNoStoreMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith(API_PREFIX) and not response.has_header(
            "Cache-Control"
        ):
            response["Cache-Control"] = "no-store"
        return response
