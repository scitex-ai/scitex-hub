"""What an API call costs, in the one sentence every page says it with.

The key page, the API guide and ``/llms.txt`` said "nothing that costs money" and
"the only limits are the rate limits", while each call was booked against the free
credit (outside AI, 2026-12-25). It names no amount: the prices stand on the price
list. The rule itself is ``services.api_admission``.
"""

from __future__ import annotations

from django.utils.translation import gettext_lazy as _

CALLS_USE_CREDIT = _(
    "Calls are paid from your credit, the free credit of each month first. When it is "
    "used up, calls that calculate something stop (on a plan billed by use they go on "
    "up to your own spending limit); reading your projects and files still works."
)


# EOF
