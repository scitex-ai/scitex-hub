#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: src/scitex_hub/_mcp_tools/api.py
"""Django API tools for FastMCP server."""

import json
import os
import time
from pathlib import Path
from typing import Optional

from ._onsite_auth import (  # noqa: F401 - re-exported public API
    ONSITE_AUDIENCE,
    ONSITE_EPOCH_HEADER,
    ONSITE_KEY_ENV,
    ONSITE_KEY_EPOCH_ENV,
    ONSITE_KEY_MAX_AGE_DAYS,
    ONSITE_KEY_PERIOD_SECONDS,
    ONSITE_MAX_SKEW_SECONDS,
    ONSITE_SECRET_ENV,
    ONSITE_SIG_HEADER,
    ONSITE_TS_HEADER,
    ONSITE_USER_HEADER,
    current_key_epoch,
    derive_onsite_key,
    issue_onsite_credentials,
    onsite_headers,
    onsite_message,
    sign_onsite,
    verify_onsite,
    wsgi_meta_key,
)


def _json(data: dict) -> str:
    return json.dumps(data, indent=2, default=str)


def _resolve_user_token() -> Optional[str]:
    """Resolve the caller's personal `scitex_xxxx` PAT.

    Resolution order (Phase-1 card #5 — MCP tools authenticate as the
    user, not as the server's TOOL_TOKEN):

    1. ``SCITEX_HUB_TOKEN`` env var (explicit, dev-friendly).
    2. ``~/.scitex/cloud/runtime/token.json`` cache produced by
       ``scitex-hub account token create`` (PR #274). Looks at the
       ``access`` key — same shape the CLI writes.

    Returns ``None`` if neither source yields a token. Caller is
    responsible for the back-compat fall-through to TOOL_TOKEN
    (``SCITEX_HUB_API_KEY``).
    """
    env_tok = os.environ.get("SCITEX_HUB_TOKEN")
    if env_tok:
        return env_tok

    # File cache — same canonical path the CLI writes (PR #274).
    try:
        from scitex_config._ecosystem import local_state

        cache = local_state.runtime_path("cloud", "token.json")
    except Exception:
        cache = Path.home() / ".scitex" / "cloud" / "runtime" / "token.json"

    try:
        if cache.exists():
            data = json.loads(cache.read_text())
            tok = data.get("access")
            if tok:
                return str(tok)
    except (json.JSONDecodeError, OSError):
        pass
    return None


def get_on_site_env(username: str = "", site_url: str = "") -> dict[str, str]:
    """Build the NON-SECRET env vars for on-site MCP (written to .mcp.json).

    Args:
        username: The container user's Django username.
        site_url: Django server URL. Falls back to SCITEX_HUB_SITE_URL env
                  var, then to http://web:8000 (Docker internal).

    No credential is ever included: these values end up in files inside
    the user's project. The per-user signing key reaches the agent through
    the terminal session's environment (``issue_onsite_credentials``).
    """
    url = site_url or os.environ.get("SCITEX_HUB_SITE_URL", "http://web:8000")
    env = {"SCITEX_HUB_IS_ON_SITE": "1", "SCITEX_HUB_URL": url}
    if username:
        env["SCITEX_HUB_USERNAME"] = username
    return env


def _get_config() -> dict:
    """Get API configuration from environment."""
    from .._config._url import HUB_URL_ENV, hub_url

    is_on_site = os.environ.get("SCITEX_HUB_IS_ON_SITE") == "1"
    return {
        "api_key": os.environ.get("SCITEX_HUB_API_KEY"),
        "base_url": (
            os.environ.get(HUB_URL_ENV, "http://web:8000") if is_on_site else hub_url()
        ),
        "is_on_site": is_on_site,
        "username": os.environ.get("SCITEX_HUB_USERNAME", ""),
        "onsite_key": os.environ.get(ONSITE_KEY_ENV, ""),
        "onsite_key_epoch": os.environ.get(ONSITE_KEY_EPOCH_ENV, ""),
    }


def _build_auth_headers(config: dict, auth_required: bool) -> dict[str, str]:
    """Compute the headers ``_make_request`` sends for one call.

    Pulled out as a pure function (config-in / headers-out) so it is
    directly testable without rewiring the HTTP transport — the test
    asserts the chosen ``Authorization`` value, not the network call.

    Auth precedence (card #5):
      1. On-site HMAC-signed headers (dev/cluster path), signed with the
         session's PER-USER derived key. Without that key no on-site header
         is sent at all (an unsigned one is not an authenticator).
      2. User PAT — SCITEX_HUB_TOKEN env, then ~/.scitex/cloud/runtime/token.json.
      3. Back-compat: server-side TOOL_TOKEN exposed as SCITEX_HUB_API_KEY.
    If none of the above resolve, raise — never send anonymous when
    ``auth_required`` is True.
    """
    headers = {"X-Requested-With": "XMLHttpRequest"}
    if not auth_required:
        return headers
    if config["is_on_site"] and config["username"]:
        key = config.get("onsite_key") or ""
        epoch = config.get("onsite_key_epoch") or ""
        if key and epoch.isdigit():
            headers.update(onsite_headers(config["username"], key, int(epoch)))
            return headers
        # No per-user on-site key in this session: fall through to the
        # user's own token rather than sending a forgeable plaintext header.
    user_token = _resolve_user_token()
    if user_token:
        headers["Authorization"] = f"Bearer {user_token}"
        return headers
    if config["api_key"]:
        headers["Authorization"] = f"Bearer {config['api_key']}"
        return headers
    raise RuntimeError(
        "no hub credential available — set SCITEX_HUB_TOKEN, "
        "run `scitex-hub account token create`, or set "
        "SCITEX_HUB_API_KEY (back-compat TOOL_TOKEN)."
    )


def credential_headers(config: dict) -> dict[str, str]:
    """The credential headers of :func:`_build_auth_headers`, or ``{}``.

    For callers that send the request without a credential and let the
    server's 401 problem explain what to do (the v1 client, ``_v1.py``).
    """
    try:
        headers = _build_auth_headers(config, auth_required=True)
    except RuntimeError:
        return {}
    headers.pop("X-Requested-With", None)
    return headers


def _make_request(
    method: str,
    endpoint: str,
    data: Optional[dict] = None,
    files: Optional[dict] = None,
    auth_required: bool = True,
) -> dict:
    """Make HTTP request to SciTeX Hub API."""
    import requests

    config = _get_config()
    url = f"{config['base_url']}{endpoint}"

    headers = _build_auth_headers(config, auth_required)

    try:
        if method.upper() == "GET":
            response = requests.get(url, headers=headers, params=data, timeout=60)
        elif method.upper() == "POST":
            if files:
                response = requests.post(
                    url, headers=headers, data=data, files=files, timeout=120
                )
            else:
                response = requests.post(url, headers=headers, json=data, timeout=60)
        elif method.upper() == "DELETE":
            response = requests.delete(url, headers=headers, timeout=30)
        else:
            return {"success": False, "error": f"Unknown method: {method}"}

        if response.status_code >= 400:
            return {
                "success": False,
                "error": f"HTTP {response.status_code}",
                "detail": response.text[:500],
            }

        try:
            result = response.json()
            result["success"] = True
            return result
        except json.JSONDecodeError:
            return {"success": True, "content": response.text}

    except requests.Timeout:
        return {"success": False, "error": "Request timed out"}
    except requests.ConnectionError:
        return {"success": False, "error": "Connection failed"}
    except Exception as e:
        return {"success": False, "error": str(e)}


def writer_endpoint(action: str, project_id: str) -> str:
    """The Writer editor API path for ``action`` on project ``owner/slug``.

    The Writer app is mounted at /apps/writer/ (generic plugin mount); its API
    resolves the project and, for compiles, the project's own claim store.
    The old /writer/api/<action>/ paths fell through to the project browser.
    """
    from urllib.parse import quote

    return f"/apps/writer/api/{action}?project={quote(project_id, safe='/')}"


def register_api_tools(mcp) -> None:
    """Register Django API tools with FastMCP server."""

    @mcp.tool()
    async def api_scholar_search(
        query: str,
        limit: int = 10,
    ) -> str:
        """Use whenever the user asks to search papers, find publications, look up scholarly articles, or mentions the SciTeX Hub scholar database; replaces raw HTTP calls to the SciTeX Hub /api/v1/scholar/search/ REST endpoint (public, no auth)."""
        result = _make_request(
            "GET",
            "/api/v1/scholar/search/",
            data={"q": query, "limit": limit},
            auth_required=False,
        )
        return _json(result)

    @mcp.tool()
    async def api_crossref_search(
        query: str,
        rows: int = 10,
        offset: int = 0,
    ) -> str:
        """Use when the user asks to search CrossRef, lookup DOI metadata by query, or enrich a bibliography via the SciTeX Hub CrossRef proxy; replaces raw HTTP calls to the SciTeX Hub /scholar/api/crossref/search/ REST endpoint (auth required)."""
        result = _make_request(
            "GET",
            "/scholar/api/crossref/search/",
            data={"query": query, "rows": rows, "offset": offset},
        )
        return _json(result)

    @mcp.tool()
    async def api_crossref_by_doi(doi: str) -> str:
        """Use when the user asks to resolve a DOI, fetch CrossRef metadata for a specific DOI, or verify a citation via SciTeX Hub; replaces raw HTTP calls to the SciTeX Hub /scholar/api/crossref/doi/ REST endpoint."""
        result = _make_request(
            "GET",
            "/scholar/api/crossref/doi/",
            data={"doi": doi},
        )
        return _json(result)

    @mcp.tool()
    async def api_writer_compile(
        project_id: str,
        document_type: str = "manuscript",
    ) -> str:
        """Use when the user asks to compile a LaTeX manuscript, build a PDF, or render a writer project on SciTeX Hub; replaces raw HTTP calls to the SciTeX Hub Writer editor compile endpoint (POST /apps/writer/api/compile?project=owner/slug), which renders the project's claims from its own claim store. ``project_id`` is "owner/slug". Starts the compile and returns {"status": "started"}; poll GET /apps/writer/api/compile/status?project=owner/slug. Document types: manuscript, supplementary, revision."""
        result = _make_request(
            "POST",
            writer_endpoint("compile", project_id),
            data={"doc_type": document_type},
        )
        return _json(result)

    @mcp.tool()
    async def api_writer_list_sections(project_id: str) -> str:
        """Use when the user asks to list manuscript sections, inspect writer project structure, or see chapter layout on SciTeX Hub; replaces raw HTTP calls to the SciTeX Hub Writer editor sections endpoint (GET /apps/writer/api/sections?project=owner/slug). ``project_id`` is "owner/slug"."""
        result = _make_request("GET", writer_endpoint("sections", project_id))
        return _json(result)

    @mcp.tool()
    async def api_project_list_files(
        project_id: str,
        path: str = "",
    ) -> str:
        """Use when the user asks to list files, browse a directory, or inspect the tree of a SciTeX Hub project; replaces raw HTTP calls to the SciTeX Hub /project/api/files/ REST endpoint."""
        result = _make_request(
            "GET",
            "/project/api/files/",
            data={"project_id": project_id, "path": path},
        )
        return _json(result)

    @mcp.tool()
    async def api_project_commit(
        project_id: str,
        message: str,
        files: Optional[list] = None,
    ) -> str:
        """Use when the user asks to commit changes, save edits, or snapshot a SciTeX Hub project to Git; replaces raw HTTP calls to the SciTeX Hub /project/api/commit/ REST endpoint. Pass files=[paths] to commit a subset, else all changes commit."""
        data = {"project_id": project_id, "message": message}
        if files:
            data["files"] = files
        result = _make_request("POST", "/project/api/commit/", data=data)
        return _json(result)

    @mcp.tool()
    async def api_enrich_bibtex(
        bibtex_content: str,
        use_cache: bool = True,
    ) -> str:
        """Use when the user asks to enrich a .bib file, fill in missing DOIs/abstracts/impact-factors, or run BibTeX enrichment via SciTeX Hub; replaces raw HTTP calls to the SciTeX Hub /scholar/bibtex/upload/ REST endpoint plus job polling."""
        import io

        # Upload file
        files = {"bibtex_file": ("input.bib", io.StringIO(bibtex_content))}
        data = {"use_cache": "true" if use_cache else "false"}

        upload_result = _make_request(
            "POST",
            "/scholar/bibtex/upload/",
            data=data,
            files=files,
        )

        if not upload_result.get("success"):
            return _json(upload_result)

        job_id = upload_result.get("job_id")
        if not job_id:
            return _json({"success": False, "error": "No job ID returned"})

        # Poll for completion
        config = _get_config()
        import requests

        max_attempts = 60
        for _ in range(max_attempts):
            # Single source of auth-header truth — this used to be a
            # second, hand-rolled copy that (like _build_auth_headers)
            # sent the forgeable plaintext on-site header. Rebuilt every
            # attempt so the on-site signature stays inside the replay
            # window during a long poll.
            headers = _build_auth_headers(config, auth_required=True)
            try:
                response = requests.get(
                    f"{config['base_url']}/scholar/api/bibtex/job/{job_id}/status/",
                    headers=headers,
                    timeout=30,
                )
                status_data = response.json()
                status = status_data.get("status")

                if status == "completed":
                    # Download result
                    download_response = requests.get(
                        f"{config['base_url']}/scholar/api/bibtex/job/{job_id}/download/",
                        headers=headers,
                        timeout=60,
                    )
                    if download_response.status_code == 200:
                        return _json(
                            {
                                "success": True,
                                "bibtex": download_response.text,
                                "job_id": job_id,
                            }
                        )
                    else:
                        return _json({"success": False, "error": "Download failed"})

                elif status in ("failed", "cancelled"):
                    return _json(
                        {"success": False, "error": f"Job {status}", "job_id": job_id}
                    )

                time.sleep(2)

            except Exception as e:
                return _json({"success": False, "error": str(e)})

        return _json({"success": False, "error": "Job timed out", "job_id": job_id})

    @mcp.tool()
    async def api_status() -> str:
        """Use when the user asks whether SciTeX Hub is up, to check API health, verify credentials, or debug a connection issue; replaces raw HTTP calls to the SciTeX Hub /api/v1/status/ REST endpoint."""
        config = _get_config()
        result = {
            "base_url": config["base_url"],
            "api_key_configured": bool(config["api_key"]),
        }

        # Try a simple health check
        try:
            import requests

            response = requests.get(
                f"{config['base_url']}/api/v1/status/",
                timeout=10,
            )
            result["cloud_status"] = (
                "online" if response.status_code == 200 else "error"
            )
            result["success"] = True
        except Exception as e:
            result["cloud_status"] = "unreachable"
            result["error"] = str(e)
            result["success"] = False

        return _json(result)


# EOF
