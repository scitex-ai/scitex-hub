"""Startup check: no signed-up user holds a compute uid the host gives to someone else.

Runs with the database checks (``migrate`` at boot, ``manage.py check
--database default``). A live collision is reported as a Warning naming the
fix (``audit_compute_uids --reissue``); starts for that user are refused
anyway at use time (``compute_identity.verify_compute_identity``), so the
check does not stop the hub from booting. Retired rows are not reported.
"""

from django.core.checks import Warning, register


@register("compute")
def check_compute_uid_collisions(app_configs=None, databases=None, **kwargs):
    if not databases:
        return []
    from django.db.utils import DatabaseError

    from .services.compute_identity import find_collisions

    try:
        live = [c for c in find_collisions() if c.live]
    except DatabaseError:
        return []  # table not migrated yet: nothing issued
    return [
        Warning(
            f"compute uid {c.uid} of {c.username!r} collides with the host: {c.reason}",
            hint="Run `manage.py audit_compute_uids --reissue`; that user's starts are refused until then.",
            id="console_app.W020",
        )
        for c in live
    ]
