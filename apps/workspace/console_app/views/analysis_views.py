"""
Data analysis views.
"""

from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from ..models import DataAnalysisJob


@login_required
def analysis(request):
    """Data analysis interface."""
    analysis_jobs = DataAnalysisJob.objects.filter(user=request.user)[:10]

    context = {
        "analysis_jobs": analysis_jobs,
        "analysis_types": DataAnalysisJob.ANALYSIS_TYPES,
    }
    return render(request, "console_app/analysis.html", context)


def templates(request):
    """SCITEX framework templates page."""
    return render(request, "console_app/templates.html")
