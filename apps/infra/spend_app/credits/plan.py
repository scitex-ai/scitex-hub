"""The caller's plan as the credit system needs it, from ``settings.CLOUD_PLAN``.

The plan id follows the same rule as ``/api/me`` (an active subscription's,
else ``CLOUD_PLAN["id"]``); its terms come from
``public_app.plan_facts``. A plan whose ``overage`` is ``"metered"`` keeps
running past the prepaid balance, up to the holder's monthly spend cap; any
other plan stops at a zero balance.
"""

from __future__ import annotations


def current_plan(user):
    """``(plan_id, Plan | None)``; ``None`` when the id is not in CLOUD_PLAN."""
    from apps.infra.accounts_app.views.me_whoami_views import _active_plan_id
    from apps.infra.public_app.plan_facts import plan_facts

    plan_id = _active_plan_id(user)
    plan = next((p for p in plan_facts(user).plans if p.id == plan_id), None)
    return plan_id, plan


def overage_metered(user) -> bool:
    _plan_id, plan = current_plan(user)
    return bool(plan and plan.metered)


__all__ = ["current_plan", "overage_metered"]
