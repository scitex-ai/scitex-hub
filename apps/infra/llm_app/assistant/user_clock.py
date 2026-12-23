"""The user's date and time, told to the model right before their message.

The Hub's operations answer in UTC (RFC 3339, ``Z``). Without the user's time
zone an assistant names the wrong day for what happened this morning in Japan.
The browser sends its IANA time zone (``time_zone``); it is only used when it
names a zone that exists.
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

RULE = "Times in tool results that end with Z are UTC"


def _zone(name: object) -> ZoneInfo | None:
    if not isinstance(name, str) or not 0 < len(name) <= 64:
        return None
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError, OSError):  # unknown, or no zone's name at all
        return None


def clock_line(time_zone: object, now: datetime | None = None) -> str:
    """One line with the present time, and how to tell the user a time."""
    now = now or datetime.now(timezone.utc)
    zone = _zone(time_zone)
    if zone is None:
        return (
            f"It is {now.astimezone(timezone.utc):%A, %Y-%m-%d %H:%M} UTC. {RULE}; the "
            "user's time zone is not known, so say UTC when you name a time."
        )
    here = now.astimezone(zone)
    offset = here.strftime("%z")
    return (
        f"For the user it is {here:%A, %Y-%m-%d %H:%M}, time zone {zone.key} "
        f"(UTC{offset[:3]}:{offset[3:]}). {RULE}: convert them, and tell the user "
        "dates and times of their own zone."
    )


# EOF
