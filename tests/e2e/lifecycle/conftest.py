#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fixtures for the beta lifecycle suite (user, execution environment, billing).

The suite walks a DEPLOYED hub from the outside, the way a new researcher or an
external agent would, with one throwaway account per run. It never runs unless
``SCITEX_E2E_LIFECYCLE_BASE_URL`` is set, so ordinary CI collection skips it.

Environment
-----------
SCITEX_E2E_LIFECYCLE_BASE_URL   hub to test, e.g. ``http://127.0.0.1:18000``
                                (an SSH tunnel to the dev hub's django port).
SCITEX_E2E_LIFECYCLE_PUBLIC_URL the hub's public origin, used for the checks
                                that an outsider (or Stripe) can reach it.
                                Defaults to the base URL.
SCITEX_E2E_LIFECYCLE_MANAGE     OPTIONAL operator hook: a shell command that runs
                                Python read from stdin inside the hub's Django,
                                e.g. ``ssh <dev-host> docker exec -i <django>
                                python /app/manage.py shell``. Used only for what
                                no outsider can see: the e-mailed sign-up code,
                                the deletion audit, the unused-balance report,
                                cleanup. Steps that need it are BLOCKED without it.
SCITEX_E2E_LIFECYCLE_EMAIL      address template for the throwaway account,
                                default ``{username}@qa.scitex.invalid``: the
                                reserved QA domain (``auth_app.internal_accounts``),
                                so the account is never mailed, never counted
                                as a user and is deactivated by cleanup even if
                                its deletion fails. Override only for a hub that
                                predates the QA domain.
SCITEX_E2E_LIFECYCLE_OUT        evidence directory (screenshots, results.json,
                                RESULTS.md); default
                                ``GITIGNORED/e2e_screenshots/lifecycle/<run>``.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import secrets
import shlex
import string
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
BASE_URL = os.getenv("SCITEX_E2E_LIFECYCLE_BASE_URL", "").rstrip("/")

#: Marker line a manage-hook snippet prints to hand JSON back to the suite.
JSON_MARK = "E2E_JSON:"

#: Throwaway accounts live on the reserved QA domain (RFC 2606 ``.invalid``);
#: the same literal as ``auth_app.internal_accounts.QA_EMAIL_DOMAIN``, which
#: this suite cannot import (it runs outside the hub's Django).
QA_EMAIL_DOMAIN = "qa.scitex.invalid"
DEFAULT_EMAIL_TEMPLATE = "{username}@" + QA_EMAIL_DOMAIN


def _run_id() -> str:
    """``golden-<date>-<n>``: the account name doubles as the run id."""
    explicit = os.getenv("SCITEX_E2E_LIFECYCLE_RUN_ID", "").strip()
    if explicit:
        return explicit
    now = _dt.datetime.now(_dt.timezone.utc)
    return f"golden-{now:%Y%m%d}-{now:%H%M%S}"


def _password() -> str:
    """A fresh password meeting every rule, never written anywhere."""
    pool = string.ascii_letters + string.digits
    core = "".join(secrets.choice(pool) for _ in range(20))
    return f"Gp{core}9!a"


@dataclass
class Row:
    group: str
    step: str
    title: str
    status: str  # PASS / FAIL / BLOCKED
    detail: str = ""
    screenshot: str = ""
    seconds: float = 0.0


@dataclass
class Run:
    """Everything one run shares: config, the throwaway account, results."""

    base_url: str
    public_url: str
    manage_cmd: str
    run_id: str
    email: str
    password: str
    out: Path
    rows: list[Row] = field(default_factory=list)
    passed: set[str] = field(default_factory=set)
    state: dict = field(default_factory=dict)
    started: float = field(default_factory=time.monotonic)

    @property
    def username(self) -> str:
        return self.run_id

    # ---- operator hook ----------------------------------------------------
    def manage(self, source: str, timeout: int = 180) -> dict:
        """Run ``source`` inside the hub's Django; return its E2E_JSON payload."""
        if not self.manage_cmd:
            raise RuntimeError("no operator hook (SCITEX_E2E_LIFECYCLE_MANAGE)")
        proc = subprocess.run(
            shlex.split(self.manage_cmd),
            input=source,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        for line in reversed(proc.stdout.splitlines()):
            if line.startswith(JSON_MARK):
                return json.loads(line[len(JSON_MARK) :])
        lines = [ln for ln in (proc.stderr or proc.stdout).splitlines() if ln.strip()]
        tail = " / ".join(lines[-2:])[-400:]  # the exception line, not the stack
        raise RuntimeError(
            f"operator hook gave no result (exit {proc.returncode}): {tail}"
        )

    # ---- results ----------------------------------------------------------
    def add(self, row: Row) -> None:
        self.rows.append(row)
        if row.status == "PASS":
            self.passed.add(row.step)
        self.write()

    def write(self) -> None:
        self.out.mkdir(parents=True, exist_ok=True)
        payload = {
            "run_id": self.run_id,
            "base_url": self.base_url,
            "public_url": self.public_url,
            "elapsed_s": round(time.monotonic() - self.started, 1),
            "rows": [r.__dict__ for r in self.rows],
        }
        (self.out / "results.json").write_text(json.dumps(payload, indent=2))
        lines = [
            f"# Lifecycle run {self.run_id}",
            "",
            f"Hub: {self.base_url} (public origin {self.public_url}); "
            f"elapsed {payload['elapsed_s']} s.",
            "",
            "| Step | What | Result | Evidence | Detail |",
            "|---|---|---|---|---|",
        ]
        for r in self.rows:
            detail = r.detail.replace("|", "/").replace("\n", " ")[:400]
            lines.append(
                f"| {r.step} | {r.title} | {r.status} | {r.screenshot} | {detail} |"
            )
        counts = {
            s: sum(r.status == s for r in self.rows)
            for s in ("PASS", "FAIL", "BLOCKED")
        }
        lines += [
            "",
            f"PASS {counts['PASS']} / FAIL {counts['FAIL']} / BLOCKED {counts['BLOCKED']}",
        ]
        (self.out / "RESULTS.md").write_text("\n".join(lines) + "\n")


@pytest.fixture(scope="session")
def run() -> Run:
    run_id = _run_id()
    out_env = os.getenv("SCITEX_E2E_LIFECYCLE_OUT", "").strip()
    out = (
        Path(out_env)
        if out_env
        else REPO_ROOT / "GITIGNORED/e2e_screenshots/lifecycle" / run_id
    )
    template = os.getenv("SCITEX_E2E_LIFECYCLE_EMAIL", DEFAULT_EMAIL_TEMPLATE)
    r = Run(
        base_url=BASE_URL,
        public_url=os.getenv("SCITEX_E2E_LIFECYCLE_PUBLIC_URL", BASE_URL).rstrip("/"),
        manage_cmd=os.getenv("SCITEX_E2E_LIFECYCLE_MANAGE", "").strip(),
        run_id=run_id,
        email=template.format(username=run_id),
        password=_password(),
        out=out,
    )
    yield r
    _cleanup(r)
    r.write()


def _cleanup(r: Run) -> None:
    """Leave nothing behind: the computing environment and the throwaway account."""
    if not r.manage_cmd:
        return
    try:
        r.state["cleanup"] = r.manage(
            CLEANUP_SNIPPET.replace("__USERNAME__", r.username)
        )
    except Exception as exc:  # noqa: BLE001 - recorded, never hides the results
        r.state["cleanup"] = {"error": str(exc)[:300]}
    (r.out / "cleanup.json").write_text(json.dumps(r.state["cleanup"], indent=2))


#: Deletes only the ONE account this run created (name starts golden-), then
#: deactivates whatever QA-domain account is still active.
CLEANUP_SNIPPET = r"""
import json
from django.contrib.auth import get_user_model
name = "__USERNAME__"
assert name.startswith("golden-"), name
out = {"user": name}
try:
    from apps.infra.workspace_app.services.environment import release_by_username
    out["environment"] = release_by_username(name)
except Exception as e:
    out["environment_error"] = type(e).__name__
try:  # B12's Stripe test clock, if its own cleanup did not run (TEST keys only)
    import stripe
    from django.conf import settings
    stripe.api_key = settings.STRIPE_SECRET_KEY
    if stripe.api_key.startswith(("sk_test_", "rk_test_")):
        left = [c for c in stripe.test_helpers.TestClock.list(limit=100).data if c.name == name]
        for c in left:
            stripe.test_helpers.TestClock.delete(c.id)
        out["test_clocks_removed"] = len(left)
except Exception as e:
    out["test_clocks_error"] = type(e).__name__
U = get_user_model()
u = U.objects.filter(username=name).first()
if u is None:
    out["account"] = "already deleted"
else:
    from apps.infra.accounts_app.services.account_deletion import delete_user_account
    try:
        delete_user_account(u)
        out["account"] = "deleted by cleanup"
    except Exception as e:
        out["account"] = f"cleanup deletion failed: {type(e).__name__}: {str(e)[:200]}"
# Safety net: no QA throwaway stays active past the end of a run -- this run's
# if its deletion failed, and any an earlier interrupted run left behind.
# Touches only accounts on the reserved QA domain.
try:
    from apps.infra.auth_app.internal_accounts import deactivate_qa_accounts
    out["qa_accounts_deactivated"] = deactivate_qa_accounts()
except Exception as e:
    out["qa_accounts_error"] = type(e).__name__
print("E2E_JSON:" + json.dumps(out))
"""


@pytest.fixture(scope="session")
def lc_browser_ctx(run):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(
            base_url=run.base_url, viewport={"width": 1280, "height": 900}
        )
        ctx.set_default_timeout(30_000)
        # SCITEX_E2E_LIFECYCLE_AI_PANEL=chat: keep the AI panel in chat mode, so
        # a page view never opens a console terminal. A hub whose frontend
        # predates "console connects only when the panel is shown" otherwise
        # resumes a stopped workspace on every page view.
        if os.getenv("SCITEX_E2E_LIFECYCLE_AI_PANEL") == "chat":
            ctx.add_init_script(
                "try { localStorage.setItem('stx-shell-ai-mode', 'chat'); } catch (e) {}"
            )
        yield ctx
        ctx.close()
        browser.close()


@pytest.fixture(scope="session")
def lc_page(lc_browser_ctx):
    return lc_browser_ctx.new_page()
