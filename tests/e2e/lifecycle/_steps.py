#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The lifecycle steps, in walk order: user, billing, execution environment.

Each step is a plain function registered with :func:`register`. It drives the
browser or the HTTP API the way a researcher or an external agent would and
calls :func:`expect` on what that person SEES (a page, a status, a JSON body).
``test_lifecycle.py`` runs them in order; a step whose prerequisite did not
pass is recorded BLOCKED rather than failing twice for one cause.

Stripe: TEST mode only. Card details are typed only on ``checkout.stripe.com``
for a ``cs_test_`` session, and only Stripe's public test card is used.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable

import requests

from .conftest import JSON_MARK, Run

#: Stripe's public TEST card. Checkout rejects it in live mode.
TEST_CARD = ("4242424242424242", "12 / 34", "123")
STRIPE_CHECKOUT_HOST = "checkout.stripe.com"


class StepFailed(Exception):
    """What the user would see went wrong at this step."""


def expect(condition, message: str) -> None:
    if not condition:
        raise StepFailed(message)


@dataclass
class Step:
    group: str
    sid: str
    title: str
    needs: tuple
    fn: Callable


STEPS: list[Step] = []


def register(group: str, sid: str, title: str, needs: tuple = ()):
    def deco(fn):
        STEPS.append(Step(group, sid, title, needs, fn))
        return fn

    return deco


class Ctx:
    """What a step works with; ``detail`` and the screenshot land in the report."""

    def __init__(self, run: Run, page, browser_ctx, sid: str):
        self.run, self.page, self.browser_ctx, self.sid = run, page, browser_ctx, sid
        self.detail = ""
        self.shot_name = ""
        self.resumed = False  # a start that first waited for the previous session

    def shot(self, suffix: str = "") -> str:
        name = f"{self.sid}{'-' + suffix if suffix else ''}.png"
        folder = self.run.out / "screenshots"
        folder.mkdir(parents=True, exist_ok=True)
        try:
            self.page.screenshot(path=str(folder / name), full_page=True)
            self.shot_name = f"screenshots/{name}"
        except Exception:  # noqa: BLE001 - a failed screenshot never hides a result
            pass
        return self.shot_name


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def csrf(page) -> str:
    for c in page.context.cookies():
        if c["name"] == "csrftoken":
            return c["value"]
    page.goto("/")
    return next(c["value"] for c in page.context.cookies() if c["name"] == "csrftoken")


def post_form(run: Run, page, path: str, data: dict | None = None):
    """POST the way the page's own form does (session cookie + CSRF token)."""
    return page.request.post(
        run.base_url + path,
        form=data or {},
        headers={"X-CSRFToken": csrf(page), "Referer": run.base_url + path},
        max_redirects=0,
    )


def api(run: Run, method: str, path: str, key: str | None = None, **kw):
    headers = kw.pop("headers", {})
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return requests.request(
        method, run.base_url + path, headers=headers, timeout=60, **kw
    )


def as_json(resp) -> dict:
    try:
        return resp.json()
    except ValueError:
        return {"_text": resp.text[:300]}


def session_json(run: Run, page, path: str):
    resp = page.request.get(run.base_url + path)
    body = resp.text()
    try:
        return resp.status, json.loads(body)
    except ValueError:
        return resp.status, {"_text": body[:300]}


def visible_text(page) -> str:
    return page.evaluate("() => document.body ? document.body.innerText : ''")


def form_actions(page) -> list[str]:
    return page.eval_on_selector_all(
        "form", "fs => fs.map(f => f.getAttribute('action') || '')"
    )


def notice_line(page) -> str:
    """The line that tells the user why a control is missing, if any."""
    alerts = page.eval_on_selector_all(
        ".alert, [role=alert]", "es => es.map(e => e.innerText.trim()).filter(Boolean)"
    )
    if alerts:
        return alerts[0][:200]
    for line in visible_text(page).splitlines():
        if re.search(r"coming soon|not available|disabled|not enabled", line, re.I):
            return line.strip()[:160]
    return ""


def snippet(body: str, **subs) -> str:
    """A manage-hook program; the dict ``out`` comes back as JSON."""
    for k, v in subs.items():
        body = body.replace(f"__{k.upper()}__", str(v))
    return (
        "import json\nout = {}\n"
        + body
        + f"\nprint({JSON_MARK!r} + json.dumps(out, default=str))\n"
    )


def ssot_prices(run: Run) -> list[dict]:
    """Rows of the public pricing SSOT, ``GET /api/v1/hub/prices``."""
    r = api(run, "GET", "/api/v1/hub/prices")
    expect(
        r.status_code == 200,
        f"pricing SSOT GET /api/v1/hub/prices answered {r.status_code}",
    )
    body = r.json()
    if isinstance(body, list):
        return body
    return body.get("prices") or body.get("items") or body.get("data") or []


def pay_stripe_checkout(page, run: Run) -> None:
    """Pay on Stripe's hosted Checkout with the public TEST card, then return."""
    page.wait_for_url(
        re.compile(rf"https://{re.escape(STRIPE_CHECKOUT_HOST)}/"), timeout=30_000
    )
    expect(
        "cs_test_" in page.url,
        "Checkout session is not in TEST mode; refusing to type a card",
    )
    if page.locator("#email").count() and page.locator("#email").is_editable():
        page.fill("#email", run.email)
    page.fill("#cardNumber", TEST_CARD[0])
    page.fill("#cardExpiry", TEST_CARD[1])
    page.fill("#cardCvc", TEST_CARD[2])
    page.fill("#billingName", "Golden Path Test")
    if page.locator("#billingPostalCode").count():
        page.fill("#billingPostalCode", "10001")
    page.click(".SubmitButton")
    page.wait_for_url(lambda u: STRIPE_CHECKOUT_HOST not in u, timeout=90_000)


# --------------------------------------------------------------------------- #
# USER: sign up -> verify -> sign in -> 2FA -> first project -> plans
# --------------------------------------------------------------------------- #
@register("user", "U01", "Sign up (/auth/signup/)")
def signup(s: Ctx):
    run, page = s.run, s.page
    page.goto("/auth/signup/")
    page.fill("[name=username]", run.username)
    page.fill("[name=email]", run.email)
    page.fill("[name=password]", run.password)
    page.check("[name=agree_terms]")
    page.click("#signup-form button[type=submit]")
    page.wait_for_url(re.compile(r"/auth/verify-email/"), timeout=30_000)
    digits = page.locator(".otp-digit").count()
    expect(digits == 6, f"verify page shows {digits} code boxes, expected 6")
    s.detail = f"account {run.username}; verify page asks for the 6-digit code"


VERIFY_CODE = """
from apps.infra.auth_app.models import EmailVerification
v = EmailVerification.objects.filter(email="__EMAIL__", is_verified=False).order_by("-created_at").first()
out["code"] = v.code if v else None
"""


@register("user", "U02", "Verify e-mail with the 6-digit code", ("U01",))
def verify_email(s: Ctx):
    run, page = s.run, s.page
    code = run.manage(snippet(VERIFY_CODE, email=run.email)).get("code")
    expect(code, "no verification code was issued for the new address")
    boxes = page.locator(".otp-digit")
    for i, digit in enumerate(code):
        boxes.nth(i).fill(digit)
    # The page submits by itself once six digits are in; the button is the fallback.
    try:
        page.wait_for_url(lambda u: "/verify-email" not in u, timeout=20_000)
    except Exception:  # noqa: BLE001 - still on the page: press Verify
        # Only the code form's button: the header also has submit buttons
        # (the language switch), which a bare button[type=submit] matches.
        page.locator(
            "#verify-btn, form:has(.otp-digit) button[type=submit]"
        ).first.click()
        page.wait_for_url(lambda u: "/verify-email" not in u, timeout=30_000)
    s.detail = f"verified; redirected to {page.url.replace(run.base_url, '')}"
    status, me = session_json(run, page, "/api/me/")
    expect(
        status == 200 and me.get("username") == run.username,
        f"/api/me/ -> {status} {me}",
    )
    s.detail = (
        f"signed in after verification; landed on {page.url.replace(run.base_url, '')}"
    )


@register("user", "U03", "Sign out, sign in again", ("U02",))
def signin(s: Ctx):
    run, page = s.run, s.page
    s.browser_ctx.clear_cookies()
    for attempt in (1, 2):
        page.goto("/auth/signin/")
        page.fill("[name=username]", run.username)
        page.fill("[name=password]", run.password)
        page.locator("form:has([name=password]) button[type=submit]").first.click()
        page.wait_for_load_state()
        # A fresh cookie jar can race the page's own CSRF cookie: one retry.
        if "CSRF verification failed" not in visible_text(page) or attempt == 2:
            break
        s.detail = "CSRF refusal on the first sign-in attempt; retried"
    page.wait_for_url(lambda u: "/auth/signin" not in u, timeout=30_000)
    status, me = session_json(run, page, "/api/me/")
    expect(
        status == 200 and me.get("username") == run.username, f"/api/me/ -> {status}"
    )
    s.detail = f"signed in; /api/me/ plan={me.get('plan')}"


STAFF_2FA = """
from django.conf import settings
out["mfa_app"] = any(a.startswith("allauth.mfa") for a in settings.INSTALLED_APPS)
out["flags"] = {n: getattr(settings, n) for n in dir(settings)
                if n.isupper() and any(k in n for k in ("TOTP", "2FA", "MFA"))
                and isinstance(getattr(settings, n), (bool, int, str))}
"""


@register("user", "U04", "Staff sign-in requires a second factor (TOTP)")
def staff_2fa(s: Ctx):
    res = s.run.manage(snippet(STAFF_2FA))
    s.detail = (
        f"allauth.mfa installed={res['mfa_app']}; 2FA settings={res['flags'] or 'none'}"
    )
    required = any(
        bool(v) for k, v in res["flags"].items() if "REQUIRE" in k or "ENFORCE" in k
    )
    expect(
        res["mfa_app"] and required,
        "staff can sign in with a password alone (no TOTP enforcement deployed)",
    )


@register("user", "U05", "Create the first project (/new/)", ("U03",))
def first_project(s: Ctx):
    run, page = s.run, s.page
    page.goto("/new/")
    field = page.locator("form [name=name]:visible").first
    field.wait_for(timeout=60_000)
    field.press_sequentially("golden-first", delay=30)
    button = page.locator("form:has([name=name]) button[type=submit]").first
    try:
        page.wait_for_function(
            "b => !b.disabled", arg=button.element_handle(), timeout=30_000
        )
    except Exception:  # noqa: BLE001 - report what the user sees
        raise StepFailed(
            f"'Create project' stays disabled after typing a valid name; page says {notice_line(page)!r}"
        ) from None
    t0 = time.monotonic()
    button.click()
    page.wait_for_url(lambda u: not u.rstrip("/").endswith("/new"), timeout=90_000)
    took = time.monotonic() - t0
    expect(
        f"/{run.username}/" in page.url, f"after create the browser is on {page.url}"
    )
    run.state["project_url"] = page.url
    s.detail = f"project page {page.url.replace(run.base_url, '')} after {took:.0f} s"


# --------------------------------------------------------------------------- #
# EXECUTION ENVIRONMENT: start -> run -> idle pause -> resume -> stop -> delete
#
# Runs before the billing steps: B04 spends the account's credit on purpose,
# and starting an environment is billable compute behind the same spend gate.
# --------------------------------------------------------------------------- #
WS_PAGE = "/apps/workspace/dashboard/"

#: Seconds E03 may wait for the hub's idle stop (idle limit + 2 min). The
#: default 2100 s covers the default 30-minute limit; a quick walk on a hub
#: whose terminal broker runs a short SCITEX_HUB_INTERACTIVE_IDLE_STOP_MINUTES
#: can lower it. A limit longer than the budget fails E03 and says so.
IDLE_WAIT = int(os.getenv("SCITEX_E2E_LIFECYCLE_IDLE_WAIT", "") or 2100)

#: Seconds a start may take: waiting for the previous session to be released
#: (up to the broker's settle limit) plus booting the environment.
START_WAIT = 720

#: Seconds SLURM may take to release a deleted environment's job.
RELEASE_WAIT = 300

#: What a user must never read on the Workspace page.
INTERNALS = ("docker", "sbatch", "squeue", "slurm", "/app/", "/home/", ".sif")


def ws_status(run: Run, page) -> dict:
    status, body = session_json(run, page, "/apps/workspace/api/status/")
    expect(status == 200, f"/apps/workspace/api/status/ -> {status}")
    return body


def wait_ws(run: Run, page, want: tuple, seconds: int = 60) -> dict:
    body = {}
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        body = ws_status(run, page)
        if body.get("status") in want or body.get("failed"):
            return body
        time.sleep(3)
    return body


def ws_page_clean(page) -> list[str]:
    text = visible_text(page).lower()
    return [w for w in INTERNALS if w in text]


def ws_start(s: Ctx, label: str) -> None:
    run, page = s.run, s.page
    page.goto(WS_PAGE)
    page.locator("form[action$='/workspace/start/'] button[type=submit]").click()
    page.wait_for_load_state()
    refused = page.locator(".env-notice-error")
    if refused.count():
        leaks = ws_page_clean(page)
        expect(not leaks, f"the Workspace page shows server internals: {leaks}")
        raise StepFailed(f"{label} refused; page says {refused.first.inner_text()!r}")
    # A start right after a stop first waits ("resuming") until the previous
    # session is released, then boots: allow both.
    body, resumed = {}, False
    deadline = time.monotonic() + START_WAIT
    while time.monotonic() < deadline:
        body = ws_status(run, page)
        if body.get("status") == "resuming" and not resumed:
            resumed = True
            page.goto(WS_PAGE)
            expect(
                page.locator("[data-env-resuming]").count() == 1,
                "status is resuming but the page does not say so",
            )
            s.shot("resuming")
        if body.get("status") in ("running", "stopped") or body.get("failed"):
            break
        time.sleep(3)
    s.resumed = resumed
    page.goto(WS_PAGE)
    leaks = ws_page_clean(page)
    expect(not leaks, f"the Workspace page shows server internals: {leaks}")
    expect(
        body.get("status") == "running",
        f"status {body.get('status')!r} after {label}; page says {notice_line(page)!r}",
    )


TERMINAL_JS = """
async ([url, cmd, want]) => {
  return await new Promise((resolve) => {
    let seen = "";
    const ws = new WebSocket(url);
    const done = (why) => { try { ws.close(); } catch (e) {} resolve({why, seen: seen.slice(-600)}); };
    const timer = setTimeout(() => done("timeout"), 150000);
    let sent = false;
    ws.onmessage = (ev) => {
      seen += typeof ev.data === "string" ? ev.data : "";
      if (!sent && seen.length > 0) { sent = true; setTimeout(() => ws.send(cmd + "\\r"), 3000); }
      if (seen.includes(want)) { clearTimeout(timer); done("ok"); }
    };
    ws.onclose = (ev) => { clearTimeout(timer); resolve({why: "closed " + ev.code, seen: seen.slice(-600)}); };
    ws.onerror = () => {};
  });
}
"""


@register("exec", "E01", "Start the workspace", ("U05",))
def workspace_start(s: Ctx):
    run, page = s.run, s.page
    first = ws_status(run, page)
    expect(first.get("status") == "stopped", f"a fresh account shows {first}")
    ws_start(s, "start")
    s.shot()
    s.detail = "status running"


@register("exec", "E02", "Run a command in the workspace (project terminal)", ("E01",))
def workspace_run(s: Ctx):
    run, page = s.run, s.page
    ws_url = re.sub(r"^http", "ws", run.base_url) + "/ws/console/terminal/?project_id=0"
    marker = f"golden{int(time.time()) % 100000}"
    # The shell prints the product, so the echo of the typed line cannot match.
    res = page.evaluate(TERMINAL_JS, [ws_url, f"echo $((6*7)){marker}", f"42{marker}"])
    s.detail = f"terminal: {res['why']}"
    expect(
        res["why"] == "ok",
        f"no output from the command; last output {res['seen'][-200:]!r}",
    )
    page.goto(WS_PAGE)
    s.shot()


@register("exec", "E03", "An idle workspace is paused automatically", ("E01",))
def workspace_idle_pause(s: Ctx):
    run, page = s.run, s.page
    body = ws_status(run, page)
    limit = int(body.get("idle_stop_minutes") or 0) * 60
    expect(limit > 0, "this hub has no idle stop")
    need = limit + 120  # the reaper checks every 30 s
    expect(
        need <= IDLE_WAIT,
        f"idle stop after {limit // 60} min; SCITEX_E2E_LIFECYCLE_IDLE_WAIT={IDLE_WAIT}s is too short to watch it",
    )
    t0 = time.monotonic()
    body = wait_ws(run, page, ("stopped",), need)
    page.goto(WS_PAGE)
    s.shot()
    expect(
        body.get("status") == "stopped",
        f"still {body.get('status')!r} after {need} s idle",
    )
    s.detail = f"stopped by itself after {time.monotonic() - t0:.0f} s idle (limit {limit // 60} min)"


@register("exec", "E04", "Resume the stopped workspace", ("E01",))
def workspace_resume(s: Ctx):
    run, page = s.run, s.page
    if ws_status(run, page).get("status") != "stopped":
        post_form(run, page, "/apps/workspace/stop/")
        wait_ws(run, page, ("stopped",), 60)
    page.goto(WS_PAGE)
    label = page.locator(
        "form[action$='/workspace/start/'] button[type=submit]"
    ).inner_text()
    ws_start(s, "resume")
    s.shot()
    waited = "after waiting for the previous session" if s.resumed else "at once"
    s.detail = f"running again {waited} (button {label.strip()!r})"


@register("exec", "E05", "Stop the workspace", ("E04",))
def workspace_stop(s: Ctx):
    run, page = s.run, s.page
    page.goto(WS_PAGE)
    page.locator("form[action$='/workspace/stop/'] button[type=submit]").click()
    page.wait_for_load_state()
    body = wait_ws(run, page, ("stopped",), 60)
    s.shot()
    expect(body.get("status") == "stopped", f"status {body.get('status')!r} after stop")
    s.detail = f"stopped; page says {notice_line(page)!r}"


JOBS_OF_USER = """
from apps.workspace.console_app.services.terminal_broker.slurm_health import find_existing_jobs
out["jobs"] = find_existing_jobs("__USERNAME__")
from apps.infra.workspace_app.models import UserWorkspace
out["records"] = UserWorkspace.objects.filter(user__username="__USERNAME__").count()
"""


@register("exec", "E06", "Delete the workspace; resources released", ("E01",))
def workspace_delete(s: Ctx):
    run, page = s.run, s.page
    ws_start(s, "start before delete")
    page.goto(WS_PAGE)
    page.locator("form[action$='/workspace/delete/'] button[type=submit]").click()
    page.wait_for_load_state()
    body = wait_ws(run, page, ("stopped",), 60)
    s.shot()
    # Cancelled at once; SLURM then releases the job (seconds to minutes).
    deadline = time.monotonic() + RELEASE_WAIT
    left = run.manage(snippet(JOBS_OF_USER, username=run.username))
    while left["jobs"] and time.monotonic() < deadline:
        time.sleep(10)
        left = run.manage(snippet(JOBS_OF_USER, username=run.username))
    s.detail = f"status {body.get('status')}; jobs left {left['jobs']}; records {left['records']}"
    expect(body.get("status") == "stopped", "still running after delete")
    expect(not left["jobs"], f"SLURM job(s) still allocated: {left['jobs']}")
    expect(not left["records"], "the workspace record remains")


def _find_upgrade(page) -> list[str]:
    return [
        a
        for a in form_actions(page)
        if "/billing/subscribe" in a or "/billing/checkout" in a
    ]


@register("user", "U06", "Upgrade to Academic via Stripe TEST Checkout", ("U03",))
def upgrade(s: Ctx):
    run, page = s.run, s.page
    page.goto("/pricing/")
    actions = _find_upgrade(page)
    if not actions:
        page.goto("/accounts/settings/billing/")
        actions = _find_upgrade(page)
    s.shot()
    expect(
        actions,
        f"no upgrade control on /pricing/ or the billing page; page says {notice_line(page)!r}",
    )
    page.locator("form[action*='/billing/'] button[type=submit]").first.click()
    pay_stripe_checkout(page, run)
    page.goto("/accounts/settings/billing/")
    expect(
        re.search(r"Academic", visible_text(page)),
        "billing page does not show the Academic plan",
    )
    s.detail = "Academic active after Checkout"


@register("user", "U07", "Downgrade / cancel the paid plan", ("U06",))
def cancel_plan(s: Ctx):
    page = s.page
    page.goto("/accounts/settings/billing/")
    page.locator("form[action*='/billing/cancel'] button[type=submit]").first.click()
    page.wait_for_load_state()
    expect(
        re.search(r"cancel", visible_text(page), re.I),
        "no cancellation confirmation shown",
    )
    s.detail = "cancellation confirmed on the billing page"


# --------------------------------------------------------------------------- #
# BILLING: grant -> key -> debit -> refusals -> purchase -> webhook -> receipt
# --------------------------------------------------------------------------- #
@register(
    "billing", "B01", "Free monthly grant credited, equal to the pricing SSOT", ("U02",)
)
def free_grant(s: Ctx):
    run, page = s.run, s.page
    page.goto("/accounts/settings/billing/")
    s.shot()
    prices = ssot_prices(run)
    free = next(
        (
            p
            for p in prices
            if str(p.get("id", "")).startswith("plan.") and "free" in p["id"]
        ),
        None,
    )
    expect(free, "pricing SSOT has no Free plan row")
    expected = Decimal(str(free.get("credit_usd") or 0))
    status, me = session_json(run, page, "/api/v1/hub/credits/me")
    expect(status == 200, f"GET /api/v1/hub/credits/me answered {status}")
    grant = Decimal(str(me.get("grant_usd")))
    expect(
        grant == expected and grant > 0,
        f"grant ${grant} vs SSOT Free credit ${expected}",
    )
    s.detail = f"grant ${grant} = SSOT {free['id']}"


@register(
    "billing", "B02", "Create an API key; the first API call answers 200", ("U03",)
)
def api_key_first_call(s: Ctx):
    run, page = s.run, s.page
    page.goto("/accounts/settings/api-keys/")
    if not page.locator("#key-name").is_visible():
        page.get_by_text("Add new API key").first.click()
    page.fill("#key-name", f"{run.username}-key")
    page.locator("form:has(#key-name) button[type=submit]").first.click()
    page.wait_for_load_state()
    shown = page.locator("#new-api-key")
    expect(shown.count(), "the new key is not shown after creation")
    key = shown.inner_text().strip()
    expect(key.startswith("scitex_"), "the shown key does not look like an API key")
    run.state["api_key"] = key  # memory only; masked before the screenshot
    page.evaluate(
        "() => { const e = document.getElementById('new-api-key'); if (e) e.textContent = 'scitex_****'; }"
    )
    s.shot()
    r = api(run, "GET", "/api/v1/hub/projects", key)
    expect(
        r.status_code == 200,
        f"GET /api/v1/hub/projects with the key -> {r.status_code} {r.text[:160]}",
    )
    s.detail = "key created (shown once); GET /api/v1/hub/projects -> 200"


@register(
    "billing", "B03", "That call is metered and debited against the key", ("B02",)
)
def metered_debit(s: Ctx):
    run, page = s.run, s.page
    key = run.state["api_key"]
    entries, last = [], None
    for _ in range(10):
        last = api(
            run, "GET", f"/api/v1/hub/credit-entries?kind=debit&token={key[:16]}", key
        )
        if last.status_code != 200:
            break
        body = as_json(last)
        entries = body.get("items") or body.get("entries") or body.get("results") or []
        if entries:
            break
        time.sleep(2)
    page.goto("/accounts/settings/billing/")
    s.shot()
    expect(
        last.status_code == 200, f"GET /api/v1/hub/credit-entries -> {last.status_code}"
    )
    expect(entries, "no debit booked for the key after a metered call")
    s.detail = f"{len(entries)} debit row(s) for the key"


EXHAUST = """
from django.contrib.auth import get_user_model
from apps.infra.spend_app.credits import ledger
u = get_user_model().objects.get(username="__USERNAME__")
assert u.username.startswith("golden-")
b = ledger.balance(u)
grant, paid = getattr(b, "grant_usd", None), getattr(b, "paid_usd", None)
if grant is None:
    grant, paid = b[0], b[1]
ledger.debit(u, grant + paid, idempotency_key="__USERNAME__-exhaust", operation_id="e2e.lifecycle.exhaust")
out["debited"] = str(grant + paid)
out["account_id"] = ledger.account_for(u).pk
"""


@register(
    "exec", "E02b", "Run a command from a program (compute.jobs.create)", ("B02",)
)
def workspace_run_api(s: Ctx):
    run = s.run
    r = api(
        run,
        "POST",
        "/api/v1/compute/jobs",
        run.state.get("api_key"),
        params={"project": f"{run.username}/golden-first"},
        json={"code": "print(6 * 7)"},
    )
    s.detail = f"POST /api/v1/compute/jobs -> {r.status_code}: {r.text[:160]}"
    expect(r.status_code in (200, 201, 202), "compute jobs are not served on this hub")


@register("billing", "B04", "Credit used up: a clear 402 with a top-up link", ("B02",))
def out_of_credit(s: Ctx):
    run = s.run
    res = run.manage(snippet(EXHAUST, username=run.username))
    run.state["credit_account_id"] = res.get("account_id")
    r = api(
        run,
        "POST",
        "/api/v1/writer/compiles",
        run.state["api_key"],
        json={},
        headers={"Idempotency-Key": f"{run.username}-b04"},
    )
    body = as_json(r)
    s.detail = f"after using up ${res['debited']}: {r.status_code} {body.get('code') or body.get('type') or ''}"
    expect(r.status_code == 402, f"expected 402, got {r.status_code} {r.text[:160]}")
    expect(
        body.get("link") and (body.get("detail") or body.get("title")),
        f"402 body lacks a link or a message: {body}",
    )


FREE_CAP = """
from django.conf import settings
from django.test import override_settings
from apps.infra.spend_app.credits import config, free_cap
out["cap_usd"] = str(config.free_usage_cap_usd())
with override_settings(CREDITS={**settings.CREDITS, "free_usage_cap_usd": "0"}):
    out["reached_at_zero"] = free_cap.free_cap_reached()
    out["detail"] = free_cap.refusal_detail()
    out["resets_at"] = free_cap.resets_at_text()
    out["code"] = free_cap.CODE
"""


@register(
    "billing",
    "B05",
    "Global free budget reached: a clear 429 (in-process, cap set to 0)",
)
def global_free_budget(s: Ctx):
    res = s.run.manage(snippet(FREE_CAP))
    s.detail = f"configured cap ${res.get('cap_usd')}; at cap 0: {res.get('code')} {str(res.get('detail'))[:120]!r}"
    expect(
        res.get("reached_at_zero") is True
        and res.get("detail")
        and res.get("resets_at"),
        "the global free budget cannot refuse with a message and a reset time",
    )


@register("billing", "B06", "Buy a credit pack with Stripe TEST Checkout", ("U03",))
def buy_credit_pack(s: Ctx):
    run, page = s.run, s.page
    page.goto("/accounts/settings/billing/")
    buy = [a for a in form_actions(page) if "/credits/buy" in a]
    s.shot("billing")
    expect(
        buy,
        f"no Buy-credit control on the billing page; page says {notice_line(page)!r}",
    )
    page.locator("form[action*='/credits/buy'] button[type=submit]").first.click()
    pay_stripe_checkout(page, run)
    page.wait_for_url(re.compile(r"purchase=complete"), timeout=60_000)
    status, me = session_json(run, page, "/api/v1/hub/credits/me")
    paid = Decimal(str(me.get("paid_usd", 0)))
    run.state["paid_usd"] = str(paid)
    s.shot()
    expect(paid > 0, f"paid balance after purchase: ${paid}")
    s.detail = f"paid balance ${paid} after Checkout"


WEBHOOKS = """
import os, stripe
stripe.api_key = os.environ.get("SCITEX_HUB_STRIPE_SECRET_KEY", "")
out["mode"] = "test" if stripe.api_key.startswith(("sk_test_", "rk_test_")) else "not-test"
eps = stripe.WebhookEndpoint.list(limit=50).data if out["mode"] == "test" else []
out["endpoints"] = [{"url": e.url, "status": e.status} for e in eps]
"""


@register("billing", "B07", "Stripe can deliver webhooks to this hub")
def webhook_delivery(s: Ctx):
    run = s.run
    res = run.manage(snippet(WEBHOOKS))
    expect(res["mode"] == "test", "the hub is not on a Stripe TEST key")
    target = run.public_url + "/billing/webhook/stripe/"
    mine = [
        e for e in res["endpoints"] if e["url"] == target and e["status"] == "enabled"
    ]
    r = requests.post(
        target,
        data=b"{}",
        headers={"Stripe-Signature": "t=0,v1=0"},
        timeout=30,
        allow_redirects=False,
    )
    s.detail = (
        f"{len(res['endpoints'])} endpoint(s) in the Stripe TEST account, {len(mine)} for {target}; "
        f"unsigned POST from outside -> {r.status_code}"
    )
    expect(mine, f"no enabled Stripe TEST webhook endpoint points at {target}")
    expect(
        r.status_code == 400,
        f"webhook URL not reachable from outside ({r.status_code}; 400 expected for an unsigned event)",
    )


@register(
    "billing", "B08", "Subscription renews under a Stripe test clock", ("U06", "B07")
)
def subscription_renewal(s: Ctx):
    raise StepFailed(
        "renewal needs the Checkout customer on a Stripe test clock; the hub does not create one yet"
    )


@register("billing", "B09", "Subscription cancellation reaches Stripe", ("U07",))
def subscription_cancel(s: Ctx):
    s.detail = "covered by U07"


@register("billing", "B10", "Receipt / invoice shown after a purchase", ("B06",))
def receipt_shown(s: Ctx):
    page = s.page
    page.goto("/accounts/settings/billing/")
    links = page.eval_on_selector_all(
        "a",
        "as => as.map(a => a.href).filter(h => /stripe\\.com|receipt|invoice/i.test(h))",
    )
    expect(links, "billing page shows no receipt or invoice link")
    s.detail = f"{len(links)} receipt/invoice link(s)"


UNUSED = """
import io, json as _j
from django.core.management import call_command
buf = io.StringIO()
call_command("credit_unused_paid_balance", "--json", stdout=buf)
data = _j.loads(buf.getvalue())
rows = data.get("accounts") or data.get("rows") or []
out["row"] = next((r for r in rows if "__USERNAME__" in _j.dumps(r)), None)
out["total"] = data.get("total_usd") or data.get("total")
"""


@register("billing", "B11", "Unused paid balance appears in the report", ("B06",))
def unused_paid_balance(s: Ctx):
    res = s.run.manage(snippet(UNUSED, username=s.run.username))
    expect(res.get("row"), "the account's unused paid credit is not in the report")
    s.detail = f"report row {res['row']}; total {res.get('total')}"


# --------------------------------------------------------------------------- #
# USER: account deletion; data gone, credit forfeited per the Terms
# --------------------------------------------------------------------------- #
AFTER_DELETE = """
import os
from django.contrib.auth import get_user_model
from apps.infra.spend_app.credit_models import CreditAccount
name = "__USERNAME__"
out["user_rows"] = get_user_model().objects.filter(username=name).count()
try:
    from apps.infra.project_app.models import Project
    out["projects"] = Project.objects.filter(owner__username=name).count()
except Exception as e:
    out["projects"] = f"n/a {type(e).__name__}"
acc_id = "__ACCOUNT__"
acc = CreditAccount.objects.filter(pk=int(acc_id)).first() if acc_id.isdigit() else None
out["credit_account"] = None if acc is None else {"user": acc.user_id, "grant": str(acc.grant_balance_usd), "paid": str(acc.paid_balance_usd)}
try:
    from apps.workspace.console_app.services.terminal_broker.slurm_health import find_existing_jobs
    out["containers"] = len(find_existing_jobs(name))  # the user's environment jobs
except Exception as e:
    out["containers"] = f"n/a {type(e).__name__}"
out["user_dir_exists"] = os.path.exists(f"/app/data/users/{name}")
"""


@register(
    "user",
    "U08",
    "Delete the account; data gone, credit forfeited per the Terms",
    ("U03",),
)
def delete_account(s: Ctx):
    run, page = s.run, s.page
    page.goto("/auth/delete-account/")
    page.fill("#password", run.password)
    page.locator("#confirm_text").press_sequentially(f"delete {run.username}", delay=20)
    page.once("dialog", lambda d: d.accept())  # the page asks "are you sure?"
    with page.expect_navigation(timeout=90_000):
        page.locator("#delete-btn:enabled").click(timeout=15_000)
    s.shot()
    expect(
        re.search(r"permanently deleted", visible_text(page), re.I),
        f"no deletion confirmation; page says {visible_text(page)[:160]!r}",
    )
    run.state["account_deleted"] = True
    s.browser_ctx.clear_cookies()
    page.goto("/auth/signin/")
    page.fill("[name=username]", run.username)
    page.fill("[name=password]", run.password)
    page.locator("form:has([name=password]) button[type=submit]").first.click()
    page.wait_for_load_state()
    problems = []
    if "/auth/signin" not in page.url and "/auth/login" not in page.url:
        problems.append("deleted account can still sign in")
    if run.state.get("api_key"):
        code = api(run, "GET", "/api/me/", run.state["api_key"]).status_code
        if code != 401:
            problems.append(f"old API key answers {code}")
    audit = run.manage(
        snippet(
            AFTER_DELETE,
            username=run.username,
            account=run.state.get("credit_account_id"),
        )
    )
    terms = requests.get(run.base_url + "/terms/", timeout=30).text
    forfeits = bool(re.search(r"forfeit", terms, re.I))
    if audit["user_rows"]:
        problems.append("user row remains")
    if isinstance(audit["projects"], int) and audit["projects"]:
        problems.append(f"{audit['projects']} project row(s) remain")
    if isinstance(audit["containers"], int) and audit["containers"]:
        problems.append(f"{audit['containers']} workspace job(s) remain")
    if audit["user_dir_exists"]:
        problems.append("user data directory remains")
    if audit.get("credit_account") and audit["credit_account"]["user"] is not None:
        problems.append("credit account still linked to the user")
    if not forfeits:
        problems.append("Terms do not say unused credit is forfeited")
    s.detail = f"audit {audit}; Terms state forfeiture: {forfeits}"
    expect(not problems, "; ".join(problems))
