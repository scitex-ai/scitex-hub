"""HTTP reverse proxy: ``/<owner>/<slug>/jupyter/<rest>`` -> the project's JupyterLab.

Rules (each one is tested):

* Signed-in owner or member of THAT project only. Anonymous: login redirect
  (safe methods) or 403; anyone else: 404, as if the project did not exist.
* The target is the project's own running JupyterLab row, validated against
  the configured gateway and port range (``_access.target_for``). Nothing in
  the request (``?port=``, ``?host=``, headers) can change it; the query
  string is forwarded only as Jupyter's own API parameters.
* No running service (including ``starting``, ``stopped``, unconfigured):
  503 with a clear message. ``running`` means SLURM RUNNING + health probe.
* The browser's ``Cookie`` and ``Authorization`` never reach Jupyter; the hub
  injects ``Authorization: token <service token>``. Only Jupyter's ``_xsrf``
  cookie round-trips, and only ``_xsrf`` comes back, scoped to base_url.
* CSRF: Jupyter's frontend sends ``X-XSRFToken`` (its own token), not the
  hub's ``csrftoken``, so Django's CSRF middleware cannot be applied here.
  The view is ``csrf_exempt`` and instead requires, for every unsafe method,
  an ``Origin`` (or, failing that, ``Referer``) whose scheme is http(s) and
  whose host is exactly this request's (ALLOWED_HOSTS-validated) host. A
  cross-site form or fetch cannot forge ``Origin``, and the hub's session
  cookie is SameSite=Lax on top.
* Bodies are capped both ways (``MAX_BODY_BYTES``); over the cap fails
  closed (413 for requests, 502 for responses), never a truncated 200.
"""

from __future__ import annotations

import http.client
import logging
import re
from datetime import timedelta
from html import escape
from http.cookies import CookieError, SimpleCookie
from urllib.parse import urlsplit

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import ValidationError
from django.http import (
    HttpResponse,
    HttpResponseForbidden,
    JsonResponse,
    StreamingHttpResponse,
)
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from ._access import (
    JupyterUnavailable,
    active_service,
    member_project_or_404,
    target_for,
    upstream_path,
)
from ._settings import load_settings
from ._status import refresh_status

logger = logging.getLogger(__name__)

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
ALLOWED_METHODS = SAFE_METHODS | {"POST", "PUT", "PATCH", "DELETE"}
XSRF_COOKIE = "_xsrf"
_XSRF_RE = re.compile(r"\A[A-Za-z0-9|:_=+/.-]{1,512}\Z")
ACCESS_MARK_INTERVAL = timedelta(seconds=60)

#: Request headers forwarded to Jupyter (everything else is dropped).
FORWARD_REQUEST_HEADERS = (
    "Accept",
    "Accept-Encoding",
    "Accept-Language",
    "Cache-Control",
    "Content-Type",
    "If-Modified-Since",
    "If-None-Match",
    "Range",
    "X-Requested-With",
    "X-XSRFToken",
)
#: Response headers passed back to the browser (hop headers never are).
FORWARD_RESPONSE_HEADERS = (
    "Accept-Ranges",
    "Cache-Control",
    "Content-Disposition",
    "Content-Encoding",
    "Content-Range",
    "Content-Security-Policy",
    "Content-Type",
    "ETag",
    "Expires",
    "Last-Modified",
    "Vary",
    "X-Content-Type-Options",
)


def same_origin(value: str | None, host: str) -> bool:
    if not value or value == "null":
        return False
    parts = urlsplit(value)
    return parts.scheme in ("http", "https") and parts.netloc.lower() == host.lower()


def unsafe_request_origin_ok(request) -> bool:
    """Origin (else Referer) must name exactly this request's host."""
    host = request.get_host()
    origin = request.headers.get("Origin")
    if origin and origin != "null":
        return same_origin(origin, host)
    return same_origin(request.headers.get("Referer"), host)


def _unavailable(rest: str, message: str, status: str = "") -> HttpResponse:
    if rest.startswith("api/"):
        return JsonResponse({"error": message, "status": status}, status=503)
    page = (
        "<!doctype html><title>JupyterLab unavailable</title>"
        f"<h1>JupyterLab unavailable</h1><p>{escape(message)}</p>"
    )
    return HttpResponse(page, status=503, content_type="text/html; charset=utf-8")


def _read_body(request, cap: int) -> bytes | None:
    """The request body, or ``None`` when it exceeds ``cap``."""
    data = request.read(cap + 1)
    return None if len(data) > cap else data


def _upstream_headers(request, target) -> dict:
    headers = {
        name: request.headers[name]
        for name in FORWARD_REQUEST_HEADERS
        if name in request.headers
    }
    headers["Host"] = f"{target.host}:{target.port}"
    headers["Authorization"] = f"token {target.token}"
    xsrf = request.COOKIES.get(XSRF_COOKIE)
    if xsrf and _XSRF_RE.match(xsrf):
        headers["Cookie"] = f"{XSRF_COOKIE}={xsrf}"
    headers["X-Forwarded-For"] = request.META.get("REMOTE_ADDR", "")
    headers["X-Forwarded-Proto"] = request.scheme
    headers["X-Forwarded-Host"] = request.get_host()
    return headers


def _relay_response(request, upstream, data: bytes, target) -> StreamingHttpResponse:
    # Returned as a streaming response (already fully read and capped) so
    # the hub's HTML-injecting middlewares (site dock, content frame) leave
    # JupyterLab's pages untouched; they skip streaming responses.
    response = StreamingHttpResponse(iter([data]), status=upstream.status)
    for name in FORWARD_RESPONSE_HEADERS:
        value = upstream.getheader(name)
        if value is not None:
            response[name] = value
    if request.method != "HEAD":
        response["Content-Length"] = str(len(data))
    location = upstream.getheader("Location")
    if location and location.startswith(target.base_url):
        response["Location"] = location
    for raw in upstream.headers.get_all("Set-Cookie") or []:
        try:
            jar = SimpleCookie(raw)
        except CookieError:
            continue
        morsel = jar.get(XSRF_COOKIE)
        if morsel is not None and _XSRF_RE.match(morsel.value):
            response.set_cookie(
                XSRF_COOKIE,
                morsel.value,
                path=target.base_url,
                secure=request.is_secure(),
                samesite="Strict",
            )
    return response


def _mark_accessed(service) -> None:
    if timezone.now() - service.last_accessed > ACCESS_MARK_INTERVAL:
        service.mark_accessed()


@csrf_exempt
def jupyter_proxy(request, username: str, slug: str, rest: str = ""):
    if request.method not in ALLOWED_METHODS:
        return HttpResponse(status=405)
    safe = request.method in SAFE_METHODS
    if not request.user.is_authenticated:
        if safe:
            return redirect_to_login(request.get_full_path())
        return HttpResponseForbidden("Sign in required")
    if not safe and not unsafe_request_origin_ok(request):
        return HttpResponseForbidden("Cross-origin request refused")
    project = member_project_or_404(request.user, username, slug)
    try:
        cfg = load_settings()
    except ValidationError as exc:
        return _unavailable(rest, "; ".join(exc.messages))
    service = active_service(project)
    if service is None:
        return _unavailable(rest, "JupyterLab is not running for this project.")
    status = refresh_status(service, cfg, max_age=cfg.status_ttl)
    if status != "running":
        return _unavailable(rest, f"JupyterLab is {status}; try again shortly.", status)
    try:
        target = target_for(service, cfg)
        if target.base_url != f"/{username}/{slug}/jupyter/":
            raise JupyterUnavailable("request path is not this service's base_url")
        path = upstream_path(target.base_url, rest)
    except JupyterUnavailable as exc:
        # Log the resolved project id, never the URL-supplied owner/slug (log injection).
        logger.warning("JupyterLab proxy refused for project %s: %s", project.pk, exc)
        return _unavailable(rest, "JupyterLab is not reachable for this project.")
    except ValueError:
        return HttpResponse("Bad path", status=400)

    body = _read_body(request, cfg.max_body_bytes)
    if body is None:
        return HttpResponse("Request body too large", status=413)
    query = request.META.get("QUERY_STRING", "")
    url = path + (f"?{query}" if query else "")
    conn = http.client.HTTPConnection(
        target.host, target.port, timeout=cfg.proxy_timeout
    )
    try:
        conn.request(
            request.method,
            url,
            body=body or None,
            headers=_upstream_headers(request, target),
        )
        upstream = conn.getresponse()
        data = upstream.read(cfg.max_body_bytes + 1)
        if len(data) > cfg.max_body_bytes:
            return HttpResponse("Upstream response too large", status=502)
        response = _relay_response(request, upstream, data, target)
    except (OSError, http.client.HTTPException) as exc:
        logger.warning("JupyterLab upstream error for %s: %s", service.service_id, exc)
        return HttpResponse("JupyterLab did not answer", status=502)
    finally:
        conn.close()
    _mark_accessed(service)
    return response
