import logging
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse, HttpResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods
from django.utils.translation import gettext
import secrets

from apps.infra.project_app.services.failed_answer import told
from .models import IntegrationConnection, ORCIDProfile
from .services import ORCIDService, BibExportService, SlackService
from apps.infra.project_app.models import Project

logger = logging.getLogger(__name__)


@login_required
def integrations_dashboard(request):
    """Main integrations dashboard"""
    connections = IntegrationConnection.objects.filter(
        user=request.user
    ).select_related("user")

    # Build connection status map to avoid multiple queries
    connection_statuses = {}
    for conn in connections:
        if conn.service not in connection_statuses:
            connection_statuses[conn.service] = {"active": False, "all": []}
        connection_statuses[conn.service]["all"].append(conn)
        if conn.status == "active":
            connection_statuses[conn.service]["active"] = True

    context = {
        "connections": connections,
        "orcid_connected": connection_statuses.get("orcid", {}).get("active", False),
        "slack_connected": connection_statuses.get("slack", {}).get("active", False),
    }

    return render(request, "integrations_app/dashboard.html", context)


# ORCID Integration Views


@login_required
def orcid_connect(request):
    """Initiate ORCID OAuth flow"""
    service = ORCIDService(user=request.user)

    # Generate state token for CSRF protection
    state = secrets.token_urlsafe(32)
    request.session["orcid_oauth_state"] = state

    authorization_url = service.get_authorization_url(state=state)
    return redirect(authorization_url)


@login_required
def orcid_callback(request):
    """Handle ORCID OAuth callback"""
    # Verify state token
    state = request.GET.get("state")
    stored_state = request.session.pop("orcid_oauth_state", None)

    if not state or state != stored_state:
        messages.error(request, _("Invalid OAuth state. Please try again."))
        return redirect("integrations_app:dashboard")

    # Get authorization code
    code = request.GET.get("code")
    if not code:
        error = request.GET.get("error", _("Unknown error"))
        messages.error(
            request, _("ORCID authorization failed: %(error)s") % {"error": error}
        )
        return redirect("integrations_app:dashboard")

    try:
        service = ORCIDService(user=request.user)

        # Exchange code for token
        token_data = service.exchange_code_for_token(code)

        # Connect user account
        service.connect_user(token_data)

        messages.success(request, _("Successfully connected your ORCID account!"))

    except Exception as e:
        logger.exception("orcid_callback failed")
        messages.error(request, told(e))

    return redirect("integrations_app:dashboard")


@login_required
def orcid_disconnect(request):
    """Disconnect ORCID account"""
    try:
        connection = IntegrationConnection.objects.get(
            user=request.user, service="orcid"
        )
        service = ORCIDService(user=request.user, connection=connection)
        service.disconnect()

        messages.success(request, _("ORCID account disconnected."))

    except IntegrationConnection.DoesNotExist:
        messages.error(request, _("No ORCID connection found."))

    return redirect("integrations_app:dashboard")


@login_required
def orcid_sync(request):
    """Manually sync ORCID profile"""
    try:
        connection = IntegrationConnection.objects.get(
            user=request.user, service="orcid", status="active"
        )
        service = ORCIDService(user=request.user, connection=connection)
        service.fetch_profile()

        messages.success(request, _("ORCID profile synced successfully."))

    except IntegrationConnection.DoesNotExist:
        messages.error(request, _("No active ORCID connection found."))
    except Exception as e:
        logger.exception("orcid_sync failed")
        messages.error(request, told(e))

    return redirect("integrations_app:dashboard")


# BibTeX Export Views


@login_required
def export_project_bib(request, project_id):
    """Export project bibliography as .bib file"""
    project = get_object_or_404(Project, id=project_id, owner=request.user)

    try:
        service = BibExportService(project)
        result = service.export_project_bibliography()

        # Read file and return as download
        with open(result["file_path"], "r", encoding="utf-8") as f:
            bib_content = f.read()

        response = HttpResponse(bib_content, content_type="application/x-bibtex")
        response["Content-Disposition"] = (
            f'attachment; filename="{project.get_filesystem_safe_name()}_references.bib"'
        )

        return response

    except Exception as e:
        logger.exception("export_project_bib failed")
        messages.error(request, told(e))
        return redirect(
            "project_app:detail", username=project.owner.username, slug=project.slug
        )


# Slack Integration Views


@login_required
def slack_configure(request):
    """Configure Slack webhook"""
    if request.method == "POST":
        webhook_url = request.POST.get("webhook_url")
        channel = request.POST.get("channel", "")
        enabled_events = request.POST.getlist("enabled_events")

        if not webhook_url:
            messages.error(request, _("Webhook URL is required."))
            return redirect("integrations_app:slack_configure")

        try:
            service = SlackService(request.user)
            webhook = service.create_webhook(
                webhook_url=webhook_url, channel=channel, enabled_events=enabled_events
            )

            messages.success(request, _("Slack webhook configured successfully!"))
            return redirect("integrations_app:dashboard")

        except Exception as e:
            logger.exception("slack_configure failed")
            messages.error(
                request,
                told(e),
            )

    # GET request - show configuration form
    available_events = [
        ("project_created", "Project Created"),
        ("project_updated", "Project Updated"),
        ("manuscript_updated", "Manuscript Updated"),
        ("analysis_completed", "Analysis Completed"),
        ("figures_generated", "Figures Generated"),
    ]

    context = {
        "available_events": available_events,
    }

    return render(request, "integrations_app/slack_configure.html", context)


@login_required
def slack_test(request, webhook_id):
    """Test Slack webhook"""
    service = SlackService(request.user)
    result = service.test_webhook(webhook_id)

    if result["success"]:
        messages.success(request, _("Test notification sent successfully!"))
    else:
        messages.error(
            request,
            _("Failed to send test notification: %(error)s")
            % {"error": result.get("error", _("Unknown error"))},
        )

    return redirect("integrations_app:dashboard")


@login_required
def slack_delete(request, webhook_id):
    """Delete Slack webhook"""
    service = SlackService(request.user)
    result = service.delete_webhook(webhook_id)

    if result["success"]:
        messages.success(request, _("Slack webhook deleted."))
    else:
        messages.error(
            request,
            _("Failed to delete webhook: %(error)s")
            % {"error": result.get("error", _("Unknown error"))},
        )

    return redirect("integrations_app:dashboard")


# API Views for AJAX requests


@login_required
@require_http_methods(["GET"])
def api_integration_status(request):
    """Get integration status for user"""
    connections = IntegrationConnection.objects.filter(user=request.user).values(
        "service", "status", "last_sync_at"
    )

    status = {}
    for conn in connections:
        status[conn["service"]] = {
            "connected": conn["status"] == "active",
            "status": conn["status"],
            "last_sync": (
                conn["last_sync_at"].isoformat() if conn["last_sync_at"] else None
            ),
        }

    return JsonResponse(status)


@login_required
@require_http_methods(["GET"])
def api_orcid_profile(request):
    """Get ORCID profile data"""
    try:
        connection = IntegrationConnection.objects.select_related("orcid_profile").get(
            user=request.user, service="orcid", status="active"
        )
        profile = connection.orcid_profile

        return JsonResponse(
            {
                "success": True,
                "profile": {
                    "orcid_id": profile.orcid_id,
                    "name": profile.get_full_name(),
                    "institution": profile.current_institution,
                    "keywords": profile.keywords,
                    "profile_url": profile.profile_url,
                },
            }
        )

    except (IntegrationConnection.DoesNotExist, ORCIDProfile.DoesNotExist):
        return JsonResponse(
            {"success": False, "error": gettext("No ORCID profile is connected.")},
            status=404,
        )
