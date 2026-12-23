"""What a person is told when something broke: never the exception's own text.

It may hold paths of the server or other parts of a stack trace. That belongs
in the log.
"""

from __future__ import annotations

from django.http import JsonResponse
from django.utils.translation import gettext as _


def failed_json() -> JsonResponse:
    """The 500 of a JSON view. The view itself logs what happened."""
    message = _("This did not work. Please try again, and tell us if it happens again.")
    return JsonResponse({"success": False, "error": message}, status=500)


__all__ = ["failed_json"]


# EOF
