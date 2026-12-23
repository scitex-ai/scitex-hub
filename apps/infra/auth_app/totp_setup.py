"""The setup key of an authenticator app survives a reload of its page.

allauth makes a new key whenever the page is opened. A phone often loads the
page again when the person comes back from the authenticator app, so the key
they had just added no longer matched and every code was wrong.
"""

import time

from allauth.core import context
from allauth.mfa.totp.forms import ActivateTOTPForm
from allauth.mfa.totp.internal.auth import SECRET_SESSION_KEY

#: Session entry: when the present key was made.
MADE_AT = "mfa.totp.secret_made_at"
KEEP_SECONDS = 10 * 60


class SetupKeyForm(ActivateTOTPForm):
    """allauth's form; a key shown less than ten minutes ago is shown again."""

    def __init__(self, *args, **kwargs):
        session = context.request.session
        fresh = time.time() - session.get(MADE_AT, 0) < KEEP_SECONDS
        shown = session.get(SECRET_SESSION_KEY) if fresh else None
        super().__init__(*args, **kwargs)
        if self.is_bound:
            return
        if shown:
            self.secret = session[SECRET_SESSION_KEY] = shown
        else:
            session[MADE_AT] = int(time.time())
