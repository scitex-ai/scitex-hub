"""Site-wide in-app alert: the highest unread spend alert, or a payment problem.

Cheap on purpose (two indexed lookups, no usage computation): it runs on every
page. The alert rows are written by the sweep / the settings page.
"""

from __future__ import annotations


def spend_banner(request):
    """The spend banner and, independently, the storage banner."""
    context = _spend_banner(request)
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return context
    try:
        storage = _storage_banner(user)
    except Exception:  # never break a page over a banner
        storage = {}
    if storage:
        context = {**context, "storage_banner": storage}
    return context


def _storage_banner(user) -> dict:
    """Grace (a grandfathered allowance is in force) or over quota.

    No disk scan: the over-quota state reads the LAST cached scan only (every
    gated write refreshes it), so the banner costs one indexed lookup.
    """
    from config.settings.quotas import get_user_quotas, quotas_of_the_plan

    from .services.gate import GIB, spend_settings_url
    from .services.usage import cached_storage_bytes

    q = get_user_quotas(user)["storage"]
    quota_gb = int(q["total_gb"])
    if q.get("grace_until"):
        from apps.workspace.console_app.models import UserQuota

        row = UserQuota.objects.filter(user=user).first()
        plan_gb = (
            row.storage_total_gb
            if row is not None and row.storage_total_gb is not None
            else int(quotas_of_the_plan(user)["storage"]["total_gb"])
        )
        return {
            "kind": "grace",
            "plan_gb": plan_gb,
            "grandfathered_gb": quota_gb,
            "grace_until": q["grace_until"],
            "url": spend_settings_url(),
        }
    used = cached_storage_bytes(user)
    if used is not None and used > quota_gb * GIB:
        return {
            "kind": "over",
            "used_gb": used / GIB,
            "quota_gb": quota_gb,
            "url": spend_settings_url(),
        }
    return {}


def _spend_banner(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    if request.path.startswith("/accounts/settings/spend/"):
        return {}  # the page itself shows the full state
    try:
        from .models import BillingAccountState
        from .services.catalog import plan_id_for, plan_terms
        from .services.gate import billing_url, spend_settings_url
        from .services.never_stopped import is_never_stopped
        from .services.notify import unread_alerts

        state = (
            BillingAccountState.objects.filter(user=user)
            .values_list("state", "grace_until")
            .first()
        )
        if state and state[0] in ("past_due", "restricted"):
            return {
                "spend_banner": {
                    "kind": state[0],
                    "grace_until": state[1],
                    "url": billing_url(),
                }
            }
        if is_never_stopped(user):
            return {}  # nothing waits: Spend controls shows the usage
        # 100 % stays up all month (new work is refused, the holder must know
        # why); 80 % shows until the holder has opened Spend controls.
        from .models import SpendAlert
        from .services.usage import period_bounds

        period, _, _ = period_bounds()
        top = (
            SpendAlert.objects.filter(user=user, period=period, threshold=100).first()
            or unread_alerts(user)
            .filter(threshold__gte=80)
            .order_by("-threshold")
            .first()
        )
        free = top is not None and not plan_terms(plan_id_for(user)).max_cap_usd
    except Exception:  # never break a page over a banner
        return {}
    if top is None:
        return {}
    return {
        "spend_banner": {
            "kind": f"cap{top.threshold}",
            "threshold": top.threshold,
            "spend_usd": top.spend_usd,
            "cap_usd": top.cap_usd,
            "free": free,
            "url": spend_settings_url(),
        }
    }
