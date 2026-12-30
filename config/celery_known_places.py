"""A background process starts only when it knows the apps' confidential places.

It has no page that could show the fault, and it keeps what it found at its
start. So it looks a few times (a busy disk, a package that is being installed)
and then ends with a line in the log; the container is started again.
"""

import logging
import time

import django
from celery.signals import beat_init, worker_init

logger = logging.getLogger(__name__)

LOOKS = 6
PAUSE_SECONDS = 5.0


def know_the_places(looks: int = LOOKS, pause: float = PAUSE_SECONDS, **_signal) -> None:
    """Return when the places are known; ``SystemExit`` when they stay unknown."""
    django.setup()
    from apps.infra.project_app.services.grades import PlacesUnknown, app_places

    for look in range(1, looks + 1):
        try:
            app_places()
            return
        except PlacesUnknown as exc:
            logger.error(
                "The confidential places of the apps are not known, look %d of %d: %s",
                look,
                looks,
                exc.__cause__,
            )
            if look < looks:
                time.sleep(pause)
    raise SystemExit("Not started: the confidential places of the apps are not known.")


worker_init.connect(know_the_places, dispatch_uid="know_the_places.worker")
beat_init.connect(know_the_places, dispatch_uid="know_the_places.beat")


# EOF
