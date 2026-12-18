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

#: Evidence widths: a phone, then a laptop (the desktop viewport stays set).
DESKTOP_VIEWPORT = {"width": 1280, "height": 900}
PHONE_AND_DESKTOP = ((390, 844, "-390"), (1280, 900, ""))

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
        """Phone (390 px) and desktop (1280 px) screenshots of the current page."""
        stem = self.sid + ("-" + suffix if suffix else "")
        folder = self.run.out / "screenshots"
        folder.mkdir(parents=True, exist_ok=True)
        try:
            for width, height, tail in PHONE_AND_DESKTOP:
                self.page.set_viewport_size({"width": width, "height": height})
                self.page.screenshot(
                    path=str(folder / (stem + tail + ".png")), full_page=True
                )
            self.shot_name = "screenshots/" + stem + ".png"
        except Exception:  # noqa: BLE001 - a failed screenshot never hides a result
            pass
        finally:
            self.page.set_viewport_size(DESKTOP_VIEWPORT)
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


#: Tries for a status read: a dev hub's server reloads when another agent
#: changes a file, and the request in flight is reset (ECONNRESET).
READ_TRIES = 4


def session_json(run: Run, page, path: str):
    for attempt in range(READ_TRIES):
        try:
            resp = page.request.get(run.base_url + path)
            break
        except Exception as exc:  # noqa: BLE001 - playwright raises plain Error
            if "ECONNRESET" not in str(exc) and "ECONNREFUSED" not in str(exc):
                raise
            if attempt == READ_TRIES - 1:
                raise
            time.sleep(5)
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


def _checkout_card_frame(page, timeout_s: float = 30.0):
    """The frame holding the card form: the page itself (older Checkout) or the
    Stripe Elements frame (Checkout since late 2026: ids ``payment-*Input``)."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        for frame in page.frames:
            try:
                if frame.locator("#payment-numberInput, #cardNumber").count():
                    return frame
            except Exception:  # noqa: BLE001 - frames come and go while loading
                continue
        time.sleep(0.5)
    raise StepFailed("Stripe Checkout showed no card form")


def _fill_first(frame, selectors: tuple, value: str) -> None:
    for selector in selectors:
        field = frame.locator(selector)
        if field.count() and field.first.is_editable():
            field.first.fill(value)
            return


def pay_stripe_checkout(page, run: Run) -> None:
    """Pay on Stripe's hosted Checkout with the public TEST card, then return."""
    page.wait_for_url(
        re.compile(rf"https://{re.escape(STRIPE_CHECKOUT_HOST)}/"), timeout=30_000
    )
    expect(
        "cs_test_" in page.url,
        "Checkout session is not in TEST mode; refusing to type a card",
    )
    frame = _checkout_card_frame(page)
    _fill_first(frame, ("#linkAuthentication-emailInput", "#email"), run.email)
    if frame is not page.main_frame:
        _fill_first(page, ("#email",), run.email)
    _fill_first(frame, ("#payment-numberInput", "#cardNumber"), TEST_CARD[0])
    _fill_first(frame, ("#payment-expiryInput", "#cardExpiry"), TEST_CARD[1])
    _fill_first(frame, ("#payment-cvcInput", "#cardCvc"), TEST_CARD[2])
    _fill_first(frame, ("#payment-nameInput", "#billingName"), "Golden Path Test")
    _fill_first(frame, ("#payment-postalCodeInput", "#billingPostalCode"), "10001")
    # Never save the test card to Link.
    opt_in = frame.locator("#payment-linkOptInInput")
    if opt_in.count() and opt_in.first.is_checked():
        opt_in.first.uncheck()
    for root in (page, frame):
        submit = root.locator(".SubmitButton, button[type=submit]")
        if submit.count() and submit.first.is_visible():
            submit.first.click()
            break
    else:
        raise StepFailed("Stripe Checkout showed no pay button")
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
from django.contrib.auth import get_user_model
from django.test import Client
name = "__USERNAME__-staff"
assert name.startswith("golden-")
U = get_user_model()
staff = U.objects.create_user(username=name, email=name + "@example.invalid", is_staff=True)
try:
    host = next((h for h in settings.ALLOWED_HOSTS if h != "*" and not h.startswith(".")), "localhost")
    c = Client()
    c.force_login(staff)  # a password-only session: no MFA step recorded
    out["mfa_app"] = any(a.startswith("allauth.mfa") for a in settings.INSTALLED_APPS)
    out["middleware"] = any(m.endswith("StaffMFAMiddleware") for m in settings.MIDDLEWARE)
    out["pages"] = {}
    for path in ("/accounts/settings/billing/", "/admin/"):
        r = c.get(path, secure=True, HTTP_HOST=host)
        out["pages"][path] = [r.status_code, r.get("Location", "")]
finally:
    from apps.infra.accounts_app.services.account_deletion import delete_user_account
    delete_user_account(staff)
    out["staff_left"] = U.objects.filter(username=name).exists()
"""


@register("user", "U04", "Staff sign-in requires a second factor (TOTP)")
def staff_2fa(s: Ctx):
    """A throwaway staff account with a password-only session (no TOTP step)
    is sent to MFA enrolment / re-authentication instead of the page. The
    account is deleted at once."""
    res = s.run.manage(snippet(STAFF_2FA, username=s.run.username))
    pages = res.get("pages", {})
    s.detail = (
        f"allauth.mfa={res.get('mfa_app')}; StaffMFAMiddleware={res.get('middleware')}; "
        f"password-only staff session: {pages}; staff account left={res.get('staff_left')}"
    )
    # Sent to TOTP enrolment / MFA re-authentication (allauth.mfa URLs live
    # under the hub's 2fa prefix), or refused outright.
    to_mfa = ("2fa", "mfa", "totp", "reauthenticate")
    blocked = all(
        (code in (302, 303) and any(k in (where or "").lower() for k in to_mfa))
        or code in (401, 403)
        for code, where in pages.values()
    )
    expect(
        res.get("mfa_app") and res.get("middleware") and pages and blocked,
        "a staff session without a second factor reaches staff pages",
    )
    expect(not res.get("staff_left"), "the throwaway staff account was not deleted")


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
    expect(
        took <= CREATE_PROJECT_MAX_SECONDS,
        f"'Create project' took {took:.0f} s (limit {CREATE_PROJECT_MAX_SECONDS} s); "
        "a new user watches a frozen form meanwhile",
    )


#: Seconds a first project may take from the click to its page. The template
#: is cloned from the Hub's local copy (writer_template_mirror); measured on
#: dev at about 3-5 s, against 10-60 s while it was fetched from GitHub.
CREATE_PROJECT_MAX_SECONDS = 15


# --------------------------------------------------------------------------- #
# EXECUTION ENVIRONMENT: start -> run -> idle pause -> resume -> stop -> delete
#
# Runs before the billing steps: B04 spends the account's credit on purpose,
# and starting an environment is billable compute behind the same spend gate.
# --------------------------------------------------------------------------- #
WS_PAGE = "/apps/workspace/dashboard/"


def open_ws_page(page, tries: int = 3) -> None:
    """Open the Workspace page. The page reloads itself when the status
    changes (environment.js), which aborts a navigation started at the same
    moment (net::ERR_ABORTED); open it again then."""
    for attempt in range(tries):
        try:
            page.goto(WS_PAGE)
            return
        except Exception as exc:  # noqa: BLE001 - playwright raises plain Error
            if "ERR_ABORTED" not in str(exc) or attempt == tries - 1:
                raise
            page.wait_for_timeout(1000)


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
    open_ws_page(page)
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
            open_ws_page(page)
            expect(
                page.locator("[data-env-resuming]").count() == 1,
                "status is resuming but the page does not say so",
            )
            s.shot("resuming")
        if body.get("status") in ("running", "stopped") or body.get("failed"):
            break
        time.sleep(3)
    s.resumed = resumed
    open_ws_page(page)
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
    open_ws_page(page)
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
    open_ws_page(page)
    s.shot()
    expect(
        body.get("status") == "stopped",
        f"still {body.get('status')!r} after {need} s idle",
    )
    s.detail = f"stopped by itself after {time.monotonic() - t0:.0f} s idle (limit {limit // 60} min)"


#: Pages a user opens after a stop. Each loads the Hub shell, whose AI panel
#: and project terminal reconnect their terminal on every page.
PAGES_AFTER_STOP = ("/", WS_PAGE)

#: Seconds to watch for a start after the page views (a start registers at once).
NO_START_WATCH = 20

#: Milliseconds each page gets after "load" to open its terminal connections.
PAGE_SETTLE_MS = 5000

#: A terminal that connects without the user's start: what every page load and
#: reconnect does. Resolves with the close code (4409 = workspace stopped).
TERMINAL_CLOSE_JS = """
async (url) => await new Promise((resolve) => {
  const ws = new WebSocket(url);
  const timer = setTimeout(() => { try { ws.close(); } catch (e) {} resolve(0); }, 60000);
  ws.onclose = (ev) => { clearTimeout(timer); resolve(ev.code); };
  ws.onerror = () => {};
})
"""


def no_start_on_page_views(s: Ctx, after: str) -> None:
    """Open pages (AI panel shown, console mode) and reconnect a terminal;
    the stopped workspace must stay stopped and no SLURM job may appear."""
    run, page = s.run, s.page
    page.evaluate(
        "() => { try { localStorage.setItem('stx-shell-ai-mode', 'console');"
        " localStorage.setItem('stx-shell-ai-panel-collapsed', 'false'); } catch (e) {} }"
    )
    # A stopped job SLURM is still releasing is not a start: compare job ids.
    before = set(run.manage(snippet(JOBS_OF_USER, username=run.username))["jobs"])
    paths = list(PAGES_AFTER_STOP)
    if run.state.get("project_url"):
        paths.append(run.state["project_url"].replace(run.base_url, ""))
    for path in paths:
        page.goto(path)  # waits for "load"; pages keep polling, so never idle
        page.wait_for_timeout(PAGE_SETTLE_MS)  # the shell connects its terminals
    s.shot("project-page")  # what the project page's terminals show
    ws_url = re.sub(r"^http", "ws", run.base_url) + "/ws/console/terminal/?project_id=0"
    code = page.evaluate(TERMINAL_CLOSE_JS, ws_url)
    time.sleep(NO_START_WATCH)
    body = ws_status(run, page)
    open_ws_page(page)
    s.shot()
    left = run.manage(snippet(JOBS_OF_USER, username=run.username))
    s.detail = (
        f"{len(paths)} pages + a terminal reconnect after {after}: status "
        f"{body.get('status')!r}, terminal closed {code}, jobs {left['jobs']}"
        f" (being released before: {sorted(before)})"
    )
    expect(body.get("status") == "stopped", f"a page view restarted it: {body}")
    expect(code == 4409, f"the terminal was not told the workspace is stopped ({code})")
    started = sorted(set(left["jobs"]) - before)
    expect(not started, f"a page view started SLURM job(s): {started}")
    expect(
        page.locator("form[action$='/workspace/start/'] button[type=submit]").count()
        == 1,
        "the Workspace page offers no Start",
    )


@register("exec", "E03b", "Opening pages after the idle stop starts nothing", ("E03",))
def workspace_idle_stays_stopped(s: Ctx):
    no_start_on_page_views(s, "the idle stop")


@register("exec", "E04", "Resume the stopped workspace", ("E01",))
def workspace_resume(s: Ctx):
    run, page = s.run, s.page
    if ws_status(run, page).get("status") != "stopped":
        post_form(run, page, "/apps/workspace/stop/")
        wait_ws(run, page, ("stopped",), 60)
    open_ws_page(page)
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
    open_ws_page(page)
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
    open_ws_page(page)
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


@register("exec", "E06b", "Opening pages after delete starts nothing", ("E06",))
def workspace_deleted_stays_stopped(s: Ctx):
    no_start_on_page_views(s, "delete")


def _find_upgrade(page) -> list[str]:
    return [
        a
        for a in form_actions(page)
        if "/billing/subscribe" in a or "/billing/checkout" in a
    ]


PLAN_STATE = """
from decimal import Decimal
from django.contrib.auth import get_user_model
from apps.infra.public_app.models import PlanSubscription
from apps.infra.spend_app.credits import ledger
from apps.infra.spend_app.services import catalog
u = get_user_model().objects.get(username="__USERNAME__")
assert u.username.startswith("golden-")
sub = PlanSubscription.objects.filter(user=u).order_by("-created_at").first()
out["plan"] = catalog.plan_id_for(u)
out["included_usd"] = str(catalog.plan_terms("subscription-student").included_compute_credit_usd)
out["grant_usd"] = str(ledger.balance(u).grant_usd)
out["status"] = sub.status if sub else None
out["subscription"] = sub.provider_subscription_id if sub else None
out["cancel_at_period_end"] = bool(sub and sub.cancel_at_period_end)
out["trial_end"] = sub.trial_end.isoformat() if sub and sub.trial_end else None
"""


def plan_state(run: Run) -> dict:
    return run.manage(snippet(PLAN_STATE, username=run.username))


@register("user", "U06", "Upgrade to Academic via Stripe TEST Checkout", ("U03",))
def upgrade(s: Ctx):
    run, page = s.run, s.page
    page.goto("/accounts/settings/billing/")
    actions = _find_upgrade(page)
    s.shot("billing")
    expect(
        actions,
        f"no upgrade control on the billing page; page says {notice_line(page)!r}",
    )
    page.locator("[data-plan-upgrade='subscription-student']").first.click()
    pay_stripe_checkout(page, run)
    page.wait_for_url(re.compile(r"subscribe=complete"), timeout=60_000)
    state = {}
    for _ in range(15):
        state = plan_state(run)
        if state.get("plan") == "subscription-student" and Decimal(
            state["grant_usd"]
        ) >= Decimal(state["included_usd"]):
            break
        time.sleep(2)
    page.goto("/accounts/settings/billing/")
    s.shot()
    text = visible_text(page)
    expect(
        state.get("plan") == "subscription-student",
        f"account plan after Checkout: {state.get('plan')} ({state.get('status')})",
    )
    expect(
        page.locator("[data-billing-trial='first-month-free']").count(),
        "billing page does not say the first month is free",
    )
    expect(
        Decimal(state["grant_usd"]) == Decimal(state["included_usd"]),
        f"included credit ${state['grant_usd']} vs SSOT ${state['included_usd']}",
    )
    expect(
        page.locator("[data-billing-cap]").count(),
        "billing page shows no monthly cap",
    )
    expect(re.search(r"Academic", text), "billing page does not name the Academic plan")
    run.state["subscription"] = state.get("subscription")
    s.detail = (
        f"Academic {state.get('status')} until {state.get('trial_end')}; "
        f"credit ${state['grant_usd']} = SSOT; cap {page.locator('[data-billing-cap]').first.get_attribute('data-billing-cap')}"
    )


@register("user", "U07", "Downgrade / cancel the paid plan", ("U06",))
def cancel_plan(s: Ctx):
    run, page = s.run, s.page
    page.goto("/accounts/settings/billing/")
    page.locator("form[action*='/billing/cancel'] button[type=submit]").first.click()
    page.wait_for_load_state()
    page.goto("/accounts/settings/billing/")
    s.shot()
    state = plan_state(run)
    expect(
        page.locator("[data-billing-renewal='ends']").count(),
        "billing page does not show the end date after cancelling",
    )
    expect(
        state.get("cancel_at_period_end")
        and state.get("plan") == "subscription-student",
        f"after cancel: cancel_at_period_end={state.get('cancel_at_period_end')} plan={state.get('plan')}",
    )
    s.detail = "cancelled at period end; plan kept until then"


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
    me = me.get("data", me)  # the v1 envelope: {"data": {...}}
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
    me = me.get("data", me)  # the v1 envelope: {"data": {...}}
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


DELIVERED = """
from apps.infra.public_app.models import BillingEvent
from apps.infra.spend_app.credit_models import CreditEntry
from django.contrib.auth import get_user_model
u = get_user_model().objects.get(username="__USERNAME__")
sessions = [e.detail.get("checkout_session") for e in CreditEntry.objects.filter(account__user=u, kind="purchase")]
rows = [
    b for b in BillingEvent.objects.filter(event_type="checkout.session.completed").order_by("-received_at")[:200]
    if (b.payload.get("data", {}).get("object", {}) or {}).get("id") in sessions
]
out["sessions"] = sessions
out["events"] = [{"id": b.event_id, "status": b.status} for b in rows]
"""


@register("billing", "B07", "Stripe can deliver webhooks to this hub", ("B06",))
def webhook_delivery(s: Ctx):
    """Stripe delivered the purchase's signed event, by whichever route the hub
    has (a Dashboard endpoint, or `stripe listen` on a host behind an access
    proxy). The public endpoint's reachability is recorded in the detail."""
    run = s.run
    target = run.public_url + "/billing/webhook/stripe/"
    r = requests.post(
        target,
        data=b"{}",
        headers={"Stripe-Signature": "t=0,v1=0"},
        timeout=30,
        allow_redirects=False,
    )
    res = {}
    for _ in range(15):
        res = run.manage(snippet(DELIVERED, username=run.username))
        if any(e["status"] == "processed" for e in res.get("events", [])):
            break
        time.sleep(2)
    s.detail = (
        f"signed checkout.session.completed for the pack: {res.get('events')}; "
        f"public {target} unsigned POST -> {r.status_code}"
    )
    expect(
        any(e["status"] == "processed" for e in res.get("events", [])),
        "no signed Stripe event for this run's purchase reached the hub",
    )


RENEW = """
import hashlib, hmac, json, os, time, uuid
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import Client
from apps.infra.public_app.models import PlanSubscription
from apps.infra.spend_app.credits import ledger
from apps.infra.spend_app.services import catalog
u = get_user_model().objects.get(username="__USERNAME__")
assert u.username.startswith("golden-")
sub = PlanSubscription.objects.filter(user=u).order_by("-created_at").first()
ledger.debit(u, Decimal("1"), idempotency_key="__USERNAME__-renew-use", operation_id="e2e.lifecycle.renew")
invoice_id = "in_e2e_renewal_" + uuid.uuid4().hex[:12]
event = {"id": "evt_e2e_" + uuid.uuid4().hex[:16], "type": "invoice.paid", "livemode": False,
  "data": {"object": {"id": invoice_id, "object": "invoice", "customer": sub.provider_customer_id,
  "status": "paid", "billing_reason": "subscription_cycle", "amount_paid": 1900, "livemode": False,
  "parent": {"type": "subscription_details", "subscription_details": {"subscription": sub.provider_subscription_id,
  "metadata": {"user_pk": str(u.pk), "pricing_id": sub.pricing_id}}}}}}
body = json.dumps(event).encode()
ts = int(time.time())
secret = os.environ["SCITEX_HUB_STRIPE_WEBHOOK_SECRET"]
sig = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
from django.conf import settings
host = next((h for h in settings.ALLOWED_HOSTS if h != "*" and not h.startswith(".")), "localhost")
resp = Client().post("/billing/webhook/stripe/", data=body, content_type="application/json",
  secure=True, HTTP_STRIPE_SIGNATURE=f"t={ts},v1={sig}", HTTP_HOST=host)
out["status"] = resp.status_code
out["grant_usd"] = str(ledger.balance(u).grant_usd)
out["included_usd"] = str(catalog.plan_terms(sub.pricing_id).included_compute_credit_usd)
"""


@register(
    "billing", "B08", "Subscription renewal grants a fresh month of credit", ("U06",)
)
def subscription_renewal(s: Ctx):
    """A renewal invoice (Stripe's signed ``invoice.paid``, replayed with the
    hub's signing secret against the real subscription) resets the included
    credit: the unused part expires and a full month is granted."""
    res = s.run.manage(snippet(RENEW, username=s.run.username))
    s.detail = f"signed renewal invoice.paid -> {res.get('status')}; grant ${res.get('grant_usd')} (SSOT ${res.get('included_usd')})"
    expect(res.get("status") == 200, f"webhook answered {res.get('status')}")
    expect(
        Decimal(res["grant_usd"]) == Decimal(res["included_usd"]),
        "renewal did not reset the included credit to the plan amount",
    )


CANCELLED_AT_STRIPE = """
import os, stripe
from django.contrib.auth import get_user_model
from apps.infra.public_app.models import PlanSubscription
stripe.api_key = os.environ.get("SCITEX_HUB_STRIPE_SECRET_KEY", "")
assert stripe.api_key.startswith(("sk_test_", "rk_test_"))
u = get_user_model().objects.get(username="__USERNAME__")
sub = PlanSubscription.objects.filter(user=u).order_by("-created_at").first()
remote = stripe.Subscription.retrieve(sub.provider_subscription_id)
out["cancel_at_period_end"] = bool(remote.cancel_at_period_end) or bool(getattr(remote, "cancel_at", None))
out["status"] = remote.status
"""


@register("billing", "B09", "Subscription cancellation reaches Stripe", ("U07",))
def subscription_cancel(s: Ctx):
    res = s.run.manage(snippet(CANCELLED_AT_STRIPE, username=s.run.username))
    s.detail = f"Stripe subscription {res.get('status')}, cancel at period end={res.get('cancel_at_period_end')}"
    expect(res.get("cancel_at_period_end"), "Stripe does not show the cancellation")


@register("billing", "B10", "Receipt / invoice shown after a purchase", ("B06",))
def receipt_shown(s: Ctx):
    page = s.page
    page.goto("/accounts/settings/billing/")
    links = page.eval_on_selector_all(
        "a",
        "as => as.map(a => a.href).filter(h => /stripe\\.com|receipt|invoice/i.test(h))",
    )
    s.shot()
    expect(links, "billing page shows no receipt or invoice link")
    s.detail = f"{len(links)} receipt/invoice link(s)"


UNUSED = """
from datetime import datetime
from django.contrib.auth import get_user_model
from apps.infra.spend_app.credits import ledger, unused_balance
u = get_user_model().objects.get(username="__USERNAME__")
today = datetime.now(unused_balance.JST).date()
report = unused_balance.unused_paid_balance(today)
paid = ledger.balance(u).paid_usd
out["paid_usd"] = str(paid)
out["unused_paid_usd"] = str(report.unused_paid_usd)
out["consistent"] = report.consistent
out["covers_account"] = paid > 0 and report.unused_paid_usd >= paid
"""


@register("billing", "B11", "Unused paid balance appears in the report", ("B06",))
def unused_paid_balance(s: Ctx):
    """The statutory unused-purchased-credit report (Mar 31 / Sep 30 reference
    dates), computed as of today, includes this account's unspent pack."""
    res = s.run.manage(snippet(UNUSED, username=s.run.username))
    s.detail = (
        f"report as of today: unused purchased ${res.get('unused_paid_usd')} "
        f"(consistent={res.get('consistent')}); this account ${res.get('paid_usd')}"
    )
    expect(
        res.get("covers_account") and res.get("consistent"),
        "the report does not cover the account's purchased credit",
    )


#: B12 runs its plan on a Stripe TEST CLOCK so the renewal can be reached in
#: minutes: the clock, its customer and subscription are Stripe test objects
#: deleted at the end of the step. The webhooks are Stripe's own, delivered to
#: the hub by whichever route it has (``stripe listen`` on dev).
OVERAGE_SETUP = """
import os, time, stripe
from decimal import Decimal
from django.conf import settings
from django.contrib.auth import get_user_model
from apps.infra.spend_app.credits import ledger
from apps.infra.spend_app.services import gate
u = get_user_model().objects.get(username="__USERNAME__")
assert u.username.startswith("golden-")
stripe.api_key = settings.STRIPE_SECRET_KEY
assert stripe.api_key.startswith(("sk_test_", "rk_test_")), "TEST keys only"
now = int(time.time())
clock = stripe.test_helpers.TestClock.create(frozen_time=now, name="__USERNAME__")
cus = stripe.Customer.create(test_clock=clock.id, email=u.email, metadata={"user_pk": str(u.pk)})
pm = stripe.PaymentMethod.attach("pm_card_visa", customer=cus.id)
stripe.Customer.modify(cus.id, invoice_settings={"default_payment_method": pm.id})
sub = stripe.Subscription.create(customer=cus.id, items=[{"price": settings.STRIPE_PRICE_IDS["subscription-student"]}],
  trial_end=now + 86400, metadata={"user_pk": str(u.pk), "pricing_id": "subscription-student"})
from apps.infra.public_app.services.billing_provider import get_billing_provider
get_billing_provider()._sync_subscription(sub, user=u)
b = ledger.balance(u)
res = ledger.debit(u, b.total_usd + Decimal("__OVER__"), idempotency_key="__USERNAME__-overage-use", operation_id="e2e.lifecycle.overage")
out["clock"], out["subscription"], out["trial_end"] = clock.id, sub.id, now + 86400
out["overage_usd"] = str(res.shortfall_usd)
out["cap_usd"] = str(gate.effective_cap(u, pricing_id="subscription-student")[0])
"""

OVERAGE_ADVANCE = """
import time, stripe
from django.conf import settings
stripe.api_key = settings.STRIPE_SECRET_KEY
assert stripe.api_key.startswith(("sk_test_", "rk_test_"))
stripe.test_helpers.TestClock.advance("__CLOCK__", frozen_time=__TO__)
for _ in range(90):
    if stripe.test_helpers.TestClock.retrieve("__CLOCK__").status == "ready":
        break
    time.sleep(2)
out["status"] = stripe.test_helpers.TestClock.retrieve("__CLOCK__").status
"""

OVERAGE_STATE = """
import stripe
from django.conf import settings
from apps.infra.spend_app.credit_models import OverageCharge
stripe.api_key = settings.STRIPE_SECRET_KEY
assert stripe.api_key.startswith(("sk_test_", "rk_test_"))
row = OverageCharge.objects.filter(subscription_id="__SUB__").order_by("-window_end").first()
out["row"] = None if row is None else {"status": row.status, "billed_usd": str(row.billed_usd),
  "metered_usd": str(row.metered_usd), "invoice": row.invoice_id, "error": row.error[:200]}
inv = None
for i in stripe.Invoice.list(subscription="__SUB__", limit=10).data:
    if i.billing_reason == "subscription_cycle":
        inv = i
        break
if inv is not None:
    lines = stripe.Invoice.list_lines(inv.id, limit=20).data
    out["invoice"] = {"id": inv.id, "status": inv.status, "amount_paid": inv.amount_paid,
      "url": inv.hosted_invoice_url, "lines": [{"amount": l.amount, "description": l.description} for l in lines]}
"""

OVERAGE_CLEANUP = """
import stripe
from django.conf import settings
stripe.api_key = settings.STRIPE_SECRET_KEY
assert stripe.api_key.startswith(("sk_test_", "rk_test_"))
stripe.test_helpers.TestClock.delete("__CLOCK__")
out["deleted"] = "__CLOCK__"
"""

#: Usage beyond the included credit that B12 books (USD).
OVERAGE_USD = "2.37"


def _overage_state(run: Run, sub: str, want, seconds: int = 120) -> dict:
    res = {}
    for _ in range(max(1, seconds // 3)):
        res = run.manage(snippet(OVERAGE_STATE, sub=sub))
        if want(res):
            break
        time.sleep(3)
    return res


@register(
    "billing",
    "B12",
    "Usage beyond the credit is on the renewal invoice, which is paid",
    ("U03",),
)
def overage_on_renewal(s: Ctx):
    """A Stripe test clock carries an Academic plan to its renewal: Stripe opens
    the draft renewal, the hub adds the period's overage to it (webhook
    ``invoice.created``), Stripe finalizes and charges the test card, and the
    Billing page and the Stripe receipt both show the overage line."""
    run, page = s.run, s.page
    setup = run.manage(snippet(OVERAGE_SETUP, username=run.username, over=OVERAGE_USD))
    clock, sub = setup["clock"], setup["subscription"]
    try:
        expected = min(Decimal(setup["overage_usd"]), Decimal(setup["cap_usd"]))
        cents = int(expected * 100)
        run.manage(snippet(OVERAGE_ADVANCE, clock=clock, to=setup["trial_end"] + 120))
        drafted = _overage_state(
            run, sub, lambda r: (r.get("row") or {}).get("status") == "invoiced"
        )
        expect(
            (drafted.get("row") or {}).get("status") == "invoiced",
            f"the hub did not add the overage to the renewal: {drafted.get('row')}",
        )
        run.manage(
            snippet(OVERAGE_ADVANCE, clock=clock, to=setup["trial_end"] + 3 * 3600)
        )
        done = _overage_state(
            run,
            sub,
            lambda r: (
                (r.get("row") or {}).get("status") == "paid"
                and (r.get("invoice") or {}).get("status") == "paid"
            ),
        )
        invoice = done.get("invoice") or {}
        line = [x for x in invoice.get("lines", []) if x["amount"] == cents]
        expect(
            invoice.get("status") == "paid", f"renewal invoice: {invoice.get('status')}"
        )
        expect(
            line and "beyond the included credit" in (line[0]["description"] or ""),
            f"no ${expected} overage line on the renewal: {invoice.get('lines')}",
        )
        expect(
            (done.get("row") or {}).get("status") == "paid",
            f"the hub does not show the overage paid: {done.get('row')}",
        )
        page.goto("/accounts/settings/billing/")
        row = page.locator(
            f"[data-billing-overage='paid'][data-billing-overage-usd='{expected:.2f}']"
        )
        shown = row.count()
        if shown:
            row.first.scroll_into_view_if_needed()
        s.shot()
        expect(shown, "the Billing page does not show the paid overage line")
        page.goto(invoice["url"])
        try:  # a paid hosted invoice folds its lines under a details link
            page.get_by_text("View invoice and payment details").first.click(
                timeout=60_000
            )
        except Exception:  # noqa: BLE001 - an unpaid one shows them already
            pass
        try:  # Stripe's hosted invoice renders its lines with JavaScript
            page.get_by_text("beyond the included credit").first.wait_for(
                timeout=60_000
            )
        except Exception:  # noqa: BLE001 - the expect below reports what was seen
            pass
        receipt = visible_text(page)
        s.shot("receipt")
        expect(
            "beyond the included credit" in receipt,
            "the Stripe receipt does not show the overage line",
        )
        s.detail = (
            f"overage ${setup['overage_usd']} (cap ${setup['cap_usd']}) -> renewal "
            f"{invoice['id']} line ${expected} + plan, paid ${invoice['amount_paid'] / 100:.2f}; "
            "Billing page + Stripe receipt show the line"
        )
    finally:
        run.state["overage_cleanup"] = run.manage(snippet(OVERAGE_CLEANUP, clock=clock))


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
    t0 = time.monotonic()
    with page.expect_navigation(timeout=90_000):
        # The click waits for the deletion request it starts; deleting an
        # account that holds Stripe subscriptions (B12 adds a second one)
        # takes longer than a plain click timeout.
        page.locator("#delete-btn:enabled").click(timeout=90_000)
    run.state["delete_seconds"] = round(time.monotonic() - t0, 1)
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
    after_delete = snippet(
        AFTER_DELETE,
        username=run.username,
        account=run.state.get("credit_account_id"),
    )
    audit = run.manage(after_delete)
    # The environment job is cancelled at once; SLURM then releases it.
    deadline = time.monotonic() + RELEASE_WAIT
    while audit["containers"] and isinstance(audit["containers"], int):
        if time.monotonic() >= deadline:
            break
        time.sleep(10)
        audit = run.manage(after_delete)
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
    s.detail = f"deleted in {run.state.get('delete_seconds')} s; audit {audit}; Terms state forfeiture: {forfeits}"
    expect(not problems, "; ".join(problems))
