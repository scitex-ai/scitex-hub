#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Health check and status API endpoints."""

from __future__ import annotations

import logging

import requests
from django.http import JsonResponse
from django.utils import timezone

from apps.infra.public_app.services.build_info import running_commit
from apps.infra.public_app.services.credential_health import run_credential_preflight

from ..compute_resources import check_container_runtime_status, check_slurm_status
from ..health_checks import (
    check_api_services,
    check_database,
    check_redis,
    check_ssh_services,
    check_user_data_permissions,
)

logger = logging.getLogger("scitex")

# Packages to report in version API
ECOSYSTEM_PACKAGES = [
    "scitex",
    "figrecipe",
    "crossref-local",
    "openalex-local",
    "scitex-writer",
    "socialia",
]


def healthz(request):
    """
    Lightweight health check endpoint for frontend status indicator.

    Only checks critical services (DB + Redis) for fast response (<1s), and
    whether this process knows the confidential places of the installed apps
    (kept after the first look; without them no material goes to an AI).

    "commit" is the full git sha this process loaded at startup ("" when
    unknown); scripts/deploy/check-deploy-lag.sh compares it with develop.
    """
    commit = running_commit()["commit"]
    try:
        status_data = {}
        check_database(status_data)
        check_redis(status_data)

        db_healthy = status_data.get("database", {}).get("health_class") == "healthy"
        redis_healthy = status_data.get("redis", {}).get("health_class") == "healthy"

        from apps.infra.project_app.services.grades import places_known

        known = places_known()
        places = "known" if known else "unknown"
        if db_healthy and redis_healthy and known:
            return JsonResponse(
                {
                    "status": "healthy",
                    "color": "#22c55e",
                    "commit": commit,
                    "app_places": places,
                }
            )
        else:
            return JsonResponse(
                {
                    "status": "error",
                    "color": "#ef4444",
                    "commit": commit,
                    "app_places": places,
                }
            )
    except Exception:
        logger.exception("Error in healthz")
        return JsonResponse(
            {"status": "error", "color": "#ef4444", "commit": commit}, status=500
        )


def server_health_status_api(request):
    """API endpoint for overall server health status (for header indicator)."""
    try:
        status_data = {"services": [], "ssh_services": [], "api_services": []}

        # Check critical services
        check_database(status_data)
        check_redis(status_data)
        check_ssh_services(status_data)
        check_api_services(status_data)
        check_slurm_status(status_data)
        check_container_runtime_status(status_data)
        check_user_data_permissions(status_data)
        status_data["credential_health"] = run_credential_preflight()
        # it counts slots, it never reconciles them.

        # Vite dev server check (DEBUG only)
        from django.conf import settings

        if settings.DEBUG:
            _check_vite_dev_server(status_data)

        # Determine overall health
        overall_status, color = _determine_overall_health(status_data)

        # Build issues list from non-healthy services
        issues = _build_issues_list(status_data)

        # Build response. Credential detail is staff-only; public output remains
        # a generic aggregate and cannot reveal which secret failed.
        payload = {
            "status": overall_status,
            "color": color,
            "timestamp": timezone.now().isoformat(),
            "issues": issues,
            "services": _build_services_dict(status_data),
        }
        if getattr(getattr(request, "user", None), "is_staff", False):
            payload["credentials"] = status_data["credential_health"]
        return JsonResponse(payload)
    except Exception:
        logger.exception("Error in server_health_status_api")
        return JsonResponse(
            {"status": "error", "color": "#ef4444", "error": "Health check failed."},
            status=500,
        )


def _determine_overall_health(status_data: dict) -> tuple[str, str]:
    """Determine overall health status and color from service statuses."""
    has_errors = False
    has_warnings = False
    has_starting = False

    # Check core services
    if status_data.get("database", {}).get("health_class") in ["unhealthy", "down"]:
        has_errors = True
    if status_data.get("redis", {}).get("health_class") in ["unhealthy", "down"]:
        has_errors = True

    # Check compute resources
    slurm = status_data.get("slurm", {})
    if slurm.get("health_class") == "unhealthy":
        has_errors = True
    elif slurm.get("health_class") == "warning":
        has_warnings = True

    apptainer = status_data.get("apptainer", {})
    if apptainer.get("health_class") == "unhealthy":
        has_errors = True
    elif apptainer.get("health_class") == "warning":
        has_warnings = True

    # Check Docker containers
    for service in status_data.get("services", []):
        if service.get("status") in ["starting", "created"]:
            has_starting = True
        elif service.get("status") not in ["running", "healthy"]:
            has_errors = True

    # Check SSH and API services (warnings only)
    for ssh in status_data.get("ssh_services", []):
        if ssh.get("health_class") in ["unhealthy", "down"]:
            has_warnings = True

    for api in status_data.get("api_services", []):
        if api.get("health_class") in ["unhealthy", "down"]:
            has_warnings = True

    # User data permissions
    if status_data.get("user_data_permissions", {}).get("health_class") == "unhealthy":
        has_warnings = True

    if status_data.get("credential_health", {}).get("overall") == "unhealthy":
        has_errors = True

    # Determine final status
    if has_errors:
        return "error", "#ef4444"
    elif has_warnings:
        return "warning", "#eab308"
    elif has_starting:
        return "starting", "#22c55e"
    else:
        return "healthy", "#22c55e"


def _build_services_dict(status_data: dict) -> dict:
    """Build services status dictionary from status_data."""
    # Container status
    containers = {}
    for service in status_data.get("services", []):
        name = service.get("name", "").lower()
        containers[name] = service.get("health_class", "unknown")

    # SSH services status
    ssh_services_status = {}
    for ssh in status_data.get("ssh_services", []):
        key = (
            ssh.get("name", "")
            .lower()
            .replace(" ", "_")
            .replace("(", "")
            .replace(")", "")
        )
        ssh_services_status[key] = ssh.get("health_class", "unknown")

    # API services status
    api_services_status = {}
    for api in status_data.get("api_services", []):
        key = api.get("name", "").lower().replace(" ", "_")
        api_services_status[key] = api.get("health_class", "unknown")

    citation_graph = status_data.get("citation_graph", {})
    user_data_perms = status_data.get("user_data_permissions", {})

    return {
        "database": status_data.get("database", {}).get("health_class", "unknown"),
        "redis": status_data.get("redis", {}).get("health_class", "unknown"),
        "slurm": status_data.get("slurm", {}).get("health_class", "unknown"),
        "apptainer": status_data.get("apptainer", {}).get("health_class", "unknown"),
        "celery_worker": containers.get("celery_worker", "unknown"),
        "celery_beat": containers.get("celery_beat", "unknown"),
        "gitea": containers.get("gitea", "unknown"),
        "nginx": containers.get("nginx", "unknown"),
        "postgres": containers.get("postgres", "unknown"),
        **ssh_services_status,
        **api_services_status,
        "citation_graph": citation_graph.get("health_class", "unknown"),
        "citation_graph_mode": citation_graph.get("mode", "unknown"),
        "user_data_permissions": user_data_perms.get("health_class", "unknown"),
        "credential_health": status_data.get("credential_health", {}).get(
            "overall", "unknown"
        ),
    }


def _check_vite_dev_server(status_data: dict) -> None:
    """Check if Vite dev server is responding (DEBUG only)."""
    try:
        resp = requests.get("http://127.0.0.1:5173/@vite/client", timeout=2)
        is_healthy = resp.status_code == 200
    except Exception:
        is_healthy = False

    status_data["vite"] = {
        "is_running": is_healthy,
        "health_class": "healthy" if is_healthy else "warning",
    }


def _build_issues_list(status_data: dict) -> list[dict]:
    """Extract non-healthy services into a flat issues list."""
    issues = []

    # Database
    db = status_data.get("database", {})
    if db.get("health_class") not in ("healthy", None):
        issues.append(
            {
                "service": "Database",
                "level": "error",
                "message": "Database connection failed",
            }
        )

    # Redis
    redis = status_data.get("redis", {})
    if redis.get("health_class") not in ("healthy", None):
        issues.append(
            {
                "service": "Redis",
                "level": "error",
                "message": "Redis connection failed",
            }
        )

    # SLURM
    slurm = status_data.get("slurm", {})
    if slurm.get("health_class") == "unhealthy":
        issues.append(
            {
                "service": "Compute",
                "level": "error",
                "message": "SLURM unavailable",
            }
        )
    elif slurm.get("health_class") == "warning":
        issues.append(
            {
                "service": "Compute",
                "level": "warning",
                "message": "Compute service degraded",
            }
        )

    # Apptainer
    apptainer = status_data.get("apptainer", {})
    if apptainer.get("health_class") in ("unhealthy", "warning"):
        issues.append(
            {
                "service": "Container Runtime",
                "level": "warning",
                "message": "Container runtime unavailable",
            }
        )

    # Vite (DEBUG only)
    vite = status_data.get("vite", {})
    if vite and vite.get("health_class") != "healthy":
        issues.append(
            {
                "service": "Vite Dev Server",
                "level": "warning",
                "message": "Not responding — JS/CSS may be broken",
            }
        )

    # SSH services
    for ssh in status_data.get("ssh_services", []):
        if ssh.get("health_class") in ("unhealthy", "down"):
            issues.append(
                {
                    "service": ssh.get("name", "SSH"),
                    "level": "warning",
                    "message": "SSH service not responding",
                }
            )

    # API services
    for api in status_data.get("api_services", []):
        if api.get("health_class") in ("unhealthy", "down"):
            issues.append(
                {
                    "service": api.get("name", "API"),
                    "level": "warning",
                    "message": "API service not responding",
                }
            )

    # User data permissions
    perms = status_data.get("user_data_permissions", {})
    if perms.get("health_class") == "unhealthy":
        issues.append(
            {
                "service": "User Data",
                "level": "warning",
                "message": "User data permissions are invalid",
            }
        )

    if status_data.get("credential_health", {}).get("overall") == "unhealthy":
        issues.append(
            {
                "service": "Internal service",
                "level": "error",
                "message": "Internal service authentication is unavailable",
            }
        )

    return issues


def versions_api(request):
    """API endpoint returning installed package versions for ecosystem health dashboard.

    Returns JSON with installed versions of scitex ecosystem packages.
    Used by scitex dev dashboard to show Docker environment versions.
    """
    from importlib.metadata import PackageNotFoundError, version

    from django.conf import settings

    packages = {}
    for pkg in ECOSYSTEM_PACKAGES:
        try:
            packages[pkg] = {"installed": version(pkg), "status": "ok"}
        except PackageNotFoundError:
            packages[pkg] = {"installed": None, "status": "not_installed"}
        except Exception:
            logger.exception("Package version check failed for %s", pkg)
            packages[pkg] = {
                "installed": None,
                "status": "error",
                "error": "Version check failed.",
            }

    # Include scitex-hub version from settings
    cloud_version = getattr(settings, "SCITEX_HUB_VERSION", "unknown")
    packages["scitex-hub"] = {"installed": cloud_version, "status": "ok"}

    # Include environment info
    env = getattr(settings, "SCITEX_ENV", "unknown")

    return JsonResponse(
        {
            "packages": packages,
            "environment": env,
            "timestamp": timezone.now().isoformat(),
        }
    )


# EOF
