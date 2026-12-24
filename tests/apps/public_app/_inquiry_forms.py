"""An inquiry form as somebody's browser sends it: the page was opened a while ago."""

import time

from django.core.signing import TimestampSigner, b62_encode

from apps.infra.public_app.services import inquiry_screening as screening


class _SignedEarlier(TimestampSigner):
    def __init__(self, seconds):
        super().__init__(salt=screening._SALT)
        self.seconds = seconds

    def timestamp(self):
        return b62_encode(int(time.time()) - self.seconds)


def opened(seconds_ago=60):
    """The two unseen fields of a page that was opened ``seconds_ago``."""
    note = _SignedEarlier(seconds_ago).sign_object("inquiry")
    return {screening.TRAP_FIELD: "", screening.OPENED_FIELD: note}
