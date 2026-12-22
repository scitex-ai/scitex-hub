"""Read-only planning for staff and a designated viewer on the development deployment."""

import json
import os
from datetime import timedelta
from pathlib import Path

from django.contrib.auth.views import redirect_to_login
from django.db.models import Count, Sum
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .credit_models import CreditEntry
from .credits import capacity, config, price_table

TIMINGS = Path(__file__).parent / "data" / "handler_timings.json"
WORKERS = (1, 2, 4, 8, 16)
RATES = (0.5, 1, 2, 5, 10)


def usage():
    return list(
        CreditEntry.objects.filter(
            created_at__gte=timezone.now() - timedelta(days=30),
            kind__in=(CreditEntry.Kind.DEBIT, CreditEntry.Kind.PROMOTION),
        )
        .exclude(operation_id="")
        .values("operation_id")
        .annotate(records=Count("pk"), rated=Sum("rated_usd"))
        .order_by("-records", "operation_id")
    )


@never_cache
@require_GET
def api_capacity(request):
    if os.environ.get("SCITEX_HUB_ENV") != "dev":
        raise Http404
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path(), "auth_app:login")
    if not (
        request.user.is_active
        and (
            request.user.is_staff
            or (
                getattr(request.user, "pk", None)
                and str(request.user.pk)
                == os.environ.get("SCITEX_HUB_CAPACITY_VIEWER_ID")
            )
        )
    ):
        raise Http404
    slots = request.GET.get("workers", "4")
    rate = request.GET.get("rate", "2")
    if slots not in map(str, WORKERS) or rate not in map(str, RATES):
        return HttpResponseBadRequest("Select an available worker count and rate.")
    scenario = capacity.report(
        price_table.load_samples(),
        rates=[float(rate)],
        workers=int(slots),
        current_fees=config.operation_fees(),
    )
    return HttpResponse(
        render_to_string(
            "spend_app/api_capacity.html",
            {
                "scenario": scenario,
                "workers": WORKERS,
                "rates": RATES,
                "rate": float(rate),
                "actual": usage(),
                "timings": json.loads(TIMINGS.read_text(encoding="utf-8")),
            },
        )
    )
