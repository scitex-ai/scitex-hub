#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/apps/accounts_app/test_umami_funnel_events.py
"""The signup-to-purchase funnel reaches Umami from the SERVER, without personal data.

Measured on prod (2026-12-01..15): Umami held 1 ``sign_up`` event against more
external signups in the database, and no project, compile or API-key event at
all. ``sign_up`` was fired by JavaScript on the e-mail verification page only,
so a Google/ORCID signup (which never renders that page), a guest upgrade, or a
browser that blocks the tracker left no trace. These tests pin the fix: every
server-confirmed funnel step is sent by the hub itself, once, best effort, and
never with a name, e-mail, id or IP in it.

No mocks: a real local HTTP server stands in for Umami's ``/api/send`` and
records exactly what the hub POSTs over the wire.
"""

from __future__ import annotations

import json
import re
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.test import RequestFactory

from apps.infra.accounts_app import funnel_events, umami_events
from apps.infra.accounts_app.funnel_events import (
    API_KEY_CREATED,
    CLIENT_EVENTS,
    CREDIT_PURCHASE_STARTED,
    EMAIL_VERIFIED,
    FIRST_COMPILE,
    FUNNEL_EVENTS,
    LEGACY_SIGN_UP,
    LIVE_PAPER_OPENED,
    PROJECT_CREATED,
    SIGNUP_COMPLETED,
)

REPO = Path(__file__).resolve().parents[3]
WEBSITE_ID = "00000000-0000-4000-8000-00000000f0e1"
USERNAME = "funnel-person-7781"
EMAIL = "funnel.person.7781@example.test"
PROJECT_NAME = "secret-grant-proposal-7781"
PASSWORD = "Very-Long-Passw0rd-xyz!"
PII = (USERNAME, EMAIL, PROJECT_NAME, "@", "127.0.0.1")


class _UmamiStandIn(BaseHTTPRequestHandler):
    """Records every POST the way Umami's collector would receive it."""

    def do_POST(self):  # noqa: N802 (http.server naming)
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        self.server.received.append(
            {
                "path": self.path,
                "ua": self.headers.get("User-Agent", ""),
                "xff": self.headers.get("X-Forwarded-For"),
                "content_type": self.headers.get("Content-Type", ""),
                "body": body,
            }
        )
        self.send_response(self.server.reply_status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    def log_message(self, *args):
        return


class _Umami:
    """A running stand-in plus helpers to read what reached it."""

    def __init__(self, server):
        self.server = server

    @property
    def port(self) -> int:
        return self.server.server_address[1]

    @property
    def received(self) -> list[dict]:
        umami_events.drain(timeout=5)
        return list(self.server.received)

    def names(self) -> list[str]:
        return [r["body"]["payload"]["name"] for r in self.received]

    def data_for(self, name: str) -> list[dict]:
        return [
            r["body"]["payload"].get("data", {})
            for r in self.received
            if r["body"]["payload"]["name"] == name
        ]

    def leaked(self, *extra: str) -> list[str]:
        """Every identifying needle that appears anywhere in what was sent."""
        blob = json.dumps([r["body"] for r in self.received])
        return [needle for needle in (*PII, *extra) if needle in blob]

    def clear(self):
        umami_events.drain(timeout=5)
        self.server.received.clear()


@pytest.fixture
def umami(settings):
    """Umami configured and listening on a real local port."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _UmamiStandIn)
    server.received = []
    server.reply_status = 200
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    settings.UMAMI_WEBSITE_ID = WEBSITE_ID
    settings.UMAMI_SCRIPT_URL = f"http://127.0.0.1:{server.server_address[1]}/script.js"
    settings.SITE_URL = "https://hub.example.test"
    try:
        yield _Umami(server)
    finally:
        umami_events.drain(timeout=5)
        server.shutdown()
        server.server_close()


@pytest.fixture
def person(db):
    return get_user_model().objects.create_user(
        username=USERNAME, email=EMAIL, password=PASSWORD
    )


def _closed_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


# ---------------------------------------------------------------- names


def test_funnel_events_are_one_ordered_tuple():
    # Arrange
    expected = (
        "signup_completed",
        "email_verified",
        "project_created",
        "first_compile",
        "live_paper_opened",
        "api_key_created",
        "credit_purchase_started",
    )
    # Act
    actual = FUNNEL_EVENTS
    # Assert
    assert actual == expected


def test_legacy_event_names_are_still_known():
    # Arrange
    every_name = set(funnel_events.ALL_EVENTS)
    # Act
    legacy = {LEGACY_SIGN_UP, EMAIL_VERIFIED}
    # Assert
    assert legacy == {"sign_up", "email_verified"} and legacy <= every_name


def test_client_events_are_only_the_purchase_click():
    # Arrange
    funnel = set(FUNNEL_EVENTS)
    # Act
    client = CLIENT_EVENTS
    # Assert
    assert client == frozenset({CREDIT_PURCHASE_STARTED}) and client <= funnel


# ---------------------------------------------------------------- transport


@pytest.mark.django_db
def test_payload_reaches_umami_api_send(
    umami, person, django_capture_on_commit_callbacks
):
    # Arrange
    umami.clear()
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        umami_events.track(SIGNUP_COMPLETED, {"method": "email"}, user=person)
    [hit] = umami.received
    # Assert
    assert {
        "path": hit["path"],
        "content_type": hit["content_type"],
        "xff": hit["xff"],
        "type": hit["body"]["type"],
        "website": hit["body"]["payload"]["website"],
        "hostname": hit["body"]["payload"]["hostname"],
        "name": hit["body"]["payload"]["name"],
        "data": hit["body"]["payload"]["data"],
        "page": hit["body"]["payload"]["url"],
    } == {
        "path": "/api/send",
        "content_type": "application/json",
        "xff": None,
        "type": "event",
        "website": WEBSITE_ID,
        "hostname": "hub.example.test",
        "name": "signup_completed",
        "data": {"method": "email"},
        "page": "/funnel/signup_completed",
    }


@pytest.mark.django_db
def test_payload_carries_no_personal_data(
    umami, person, django_capture_on_commit_callbacks
):
    # Arrange
    umami.clear()
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        umami_events.track(SIGNUP_COMPLETED, {"method": "email"}, user=person)
    # Assert
    assert umami.leaked() == []


@pytest.mark.django_db
def test_user_agent_is_browser_like_so_umami_keeps_it(
    umami, django_capture_on_commit_callbacks
):
    # Arrange
    umami.clear()
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        umami_events.track(PROJECT_CREATED, {"first_project": True})
    [hit] = umami.received
    # Assert
    assert hit["ua"].startswith("Mozilla/5.0") and not re.search(
        r"bot|crawl|spider|python|urllib", hit["ua"], re.I
    )


@pytest.mark.django_db
def test_nothing_is_sent_before_commit(umami, django_capture_on_commit_callbacks):
    # Arrange
    umami.clear()
    # Act
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        umami_events.track(PROJECT_CREATED, {"first_project": True})
    # Assert
    assert (umami.received, len(callbacks)) == ([], 1)


@pytest.mark.django_db
def test_identifying_values_are_dropped(umami, django_capture_on_commit_callbacks):
    # Arrange
    umami.clear()
    data = {
        "first_project": True,
        "owner": EMAIL,
        "title": "A Grant Proposal With Spaces",
        "nested": {"a": 1},
    }
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        umami_events.track(PROJECT_CREATED, data)
    # Assert
    assert umami.data_for(PROJECT_CREATED) == [{"first_project": True}]


@pytest.mark.django_db
def test_unknown_event_is_refused_without_raising(
    umami, django_capture_on_commit_callbacks
):
    # Arrange
    umami.clear()
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        result = umami_events.track("made_up_event")
    # Assert
    assert (result, umami.received) == (False, [])


@pytest.mark.django_db
def test_opted_out_user_sends_nothing(
    umami, person, django_capture_on_commit_callbacks
):
    # Arrange
    person.profile.analytics_opt_out = True
    person.profile.save()
    umami.clear()
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        result = umami_events.track(SIGNUP_COMPLETED, {"method": "email"}, user=person)
    # Assert
    assert (result, umami.received) == (False, [])


@pytest.mark.django_db
def test_unconfigured_is_a_no_op(settings, django_capture_on_commit_callbacks):
    # Arrange
    settings.UMAMI_WEBSITE_ID = ""
    # Act
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        result = umami_events.track(SIGNUP_COMPLETED, {"method": "email"})
    # Assert
    assert (result, callbacks) == (False, [])


@pytest.mark.django_db
def test_missing_script_url_is_a_no_op(settings, django_capture_on_commit_callbacks):
    # Arrange
    settings.UMAMI_WEBSITE_ID = WEBSITE_ID
    settings.UMAMI_SCRIPT_URL = ""
    # Act
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        result = umami_events.track(SIGNUP_COMPLETED, {"method": "email"})
    # Assert
    assert (result, callbacks) == (False, [])


def test_send_to_a_dead_umami_returns_false():
    # Arrange
    endpoint = f"http://127.0.0.1:{_closed_port()}/api/send"
    # Act
    ok = umami_events._send(endpoint, {"type": "event", "payload": {}})
    # Assert
    assert ok is False


def test_send_to_an_erroring_umami_returns_false(umami):
    # Arrange
    umami.server.reply_status = 500
    # Act
    ok = umami_events._send(f"http://127.0.0.1:{umami.port}/api/send", {"a": 1})
    # Assert
    assert ok is False


@pytest.mark.django_db
def test_track_never_raises_when_umami_is_down(
    settings, django_capture_on_commit_callbacks
):
    # Arrange
    settings.UMAMI_WEBSITE_ID = WEBSITE_ID
    settings.UMAMI_SCRIPT_URL = f"http://127.0.0.1:{_closed_port()}/script.js"
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        result = umami_events.track(SIGNUP_COMPLETED, {"method": "email"})
    drained = umami_events.drain(timeout=10)
    # Assert
    assert (result, drained) == (True, True)


@pytest.mark.django_db
def test_sending_happens_off_the_request_thread(
    umami, django_capture_on_commit_callbacks
):
    # Arrange
    umami.clear()
    caller = threading.current_thread().name
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        umami_events.track(PROJECT_CREATED, {"first_project": True})
    names = umami_events.last_sender_thread_names()
    # Assert
    assert names and caller not in names


# ---------------------------------------------------------------- signup


@pytest.fixture
def email_signup(umami, client, django_capture_on_commit_callbacks):
    """POST the real signup form once; return the response."""
    umami.clear()
    form = {
        "username": USERNAME,
        "email": EMAIL,
        "password": PASSWORD,
        "agree_terms": "on",
    }
    with django_capture_on_commit_callbacks(execute=True):
        return client.post("/auth/signup/", form)


@pytest.mark.django_db
def test_email_signup_creates_the_account(email_signup):
    # Arrange
    User = get_user_model()
    # Act
    created = User.objects.filter(username=USERNAME).exists()
    # Assert
    assert (email_signup.status_code, created) == (302, True)


@pytest.mark.django_db
def test_email_signup_emits_signup_and_legacy_sign_up(email_signup, umami):
    # Arrange
    expected = {SIGNUP_COMPLETED: 1, LEGACY_SIGN_UP: 1}
    # Act
    names = umami.names()
    # Assert
    assert {n: names.count(n) for n in expected} == expected


@pytest.mark.django_db
def test_email_signup_reports_only_the_method(email_signup, umami):
    # Arrange
    expected = [{"method": "email"}]
    # Act
    data = umami.data_for(SIGNUP_COMPLETED)
    # Assert
    assert (data, umami.leaked()) == (expected, [])


@pytest.mark.django_db
def test_social_signup_emits_once(umami, person, django_capture_on_commit_callbacks):
    # Arrange
    from apps.infra.auth_app.onboarding import begin_social_signup

    umami.clear()
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        begin_social_signup(person, "google")
        begin_social_signup(person, "google")  # a replayed allauth callback
    # Assert
    assert (
        sorted(umami.names()),
        umami.data_for(SIGNUP_COMPLETED),
        umami.leaked(),
    ) == (sorted([SIGNUP_COMPLETED, LEGACY_SIGN_UP]), [{"method": "google"}], [])


@pytest.mark.django_db
def test_email_verified_emits_once(umami, person, django_capture_on_commit_callbacks):
    # Arrange
    from apps.infra.auth_app.onboarding import mark_verified

    umami.clear()
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        mark_verified(person, source="email")
        mark_verified(person, source="email")  # a double-submitted code
    # Assert
    assert (umami.names(), umami.leaked()) == ([EMAIL_VERIFIED], [])


# ---------------------------------------------------------------- product


@pytest.mark.django_db
def test_project_created_flags_only_the_first(
    umami, person, django_capture_on_commit_callbacks
):
    # Arrange
    from apps.infra.project_app.models import Project

    # Account provisioning may already have made a starter project.
    Project.objects.filter(owner=person, is_home=False).delete()
    umami.clear()
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        first = Project.objects.create(
            name=PROJECT_NAME, slug=PROJECT_NAME, owner=person, is_home=False
        )
        first.save()  # an update is not a creation
        Project.objects.create(
            name=PROJECT_NAME + "-2",
            slug=PROJECT_NAME + "-2",
            owner=person,
            is_home=False,
        )
    # Sends run on parallel threads, so arrival order is not creation order.
    created = sorted(d.get("first_project") for d in umami.data_for(PROJECT_CREATED))
    # Assert
    assert (created, umami.leaked(str(first.uid))) == ([False, True], [])


@pytest.mark.django_db
def test_home_project_is_not_a_funnel_step(
    umami, person, django_capture_on_commit_callbacks
):
    # Arrange
    from apps.infra.project_app.models import Project

    umami.clear()
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        Project.objects.create(name="home", slug="home-x", owner=person, is_home=True)
    # Assert
    assert PROJECT_CREATED not in umami.names()


@pytest.mark.django_db
def test_api_key_created(umami, person, django_capture_on_commit_callbacks):
    # Arrange
    from apps.infra.accounts_app.models import APIKey

    umami.clear()
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        key = APIKey.objects.create(
            user=person,
            name="my laptop key",
            key_prefix="stx_abcd1234",
            key_hash="f" * 64,
        )
        key.save()  # an update is not a creation
    # Assert
    assert (
        umami.names(),
        umami.data_for(API_KEY_CREATED),
        umami.leaked("stx_abcd1234", "my laptop key"),
    ) == ([API_KEY_CREATED], [{"first_key": True}], [])


@pytest.mark.django_db
def test_first_compile_only_once(umami, person, django_capture_on_commit_callbacks):
    # Arrange
    umami.clear()
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        first = umami_events.record_first_compile(person, kind="full")
        second = umami_events.record_first_compile(person, kind="full")
        third = umami_events.record_first_compile(person, kind="preview")
    # Assert
    assert (
        (first, second, third),
        umami.names(),
        umami.data_for(FIRST_COMPILE),
    ) == ((True, False, False), [FIRST_COMPILE], [{"kind": "full"}])


def test_first_compile_ignores_a_missing_user():
    # Arrange
    user = None
    # Act
    result = umami_events.record_first_compile(user, kind="full")
    # Assert
    assert result is False


@pytest.mark.django_db
def test_live_paper_opened_on_a_successful_page_only(
    umami, person, django_capture_on_commit_callbacks
):
    # Arrange
    rf = RequestFactory()

    def ok(request, *args, **kwargs):
        return HttpResponse("ok")

    def missing(request, *args, **kwargs):
        return HttpResponse("no", status=404)

    tracked_ok = umami_events.track_page_view(LIVE_PAPER_OPENED)(ok)
    tracked_missing = umami_events.track_page_view(LIVE_PAPER_OPENED)(missing)
    page = rf.get("/apps/live-paper/", {"project": f"{USERNAME}/{PROJECT_NAME}"})
    page.user = person
    api_post = rf.post("/apps/live-paper/")
    api_post.user = person
    gone = rf.get("/apps/live-paper/")
    gone.user = person
    umami.clear()
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        tracked_ok(page)
        tracked_ok(api_post)
        tracked_missing(gone)
    # Assert
    assert (
        umami.names(),
        umami.data_for(LIVE_PAPER_OPENED),
        umami.leaked(),
    ) == ([LIVE_PAPER_OPENED], [{"signed_in": True}], [])


def test_live_paper_viewer_route_is_tracked():
    # Arrange
    pytest.importorskip("scitex_live_paper")
    from django.urls import resolve

    # Act
    match = resolve("/apps/live-paper/")
    # Assert
    assert getattr(match.func, "funnel_event", None) == LIVE_PAPER_OPENED


# ---------------------------------------------------------------- client hooks


def test_templates_only_use_known_client_event_names():
    # Arrange
    pattern = re.compile(r'data-funnel-event="([^"]+)"')
    found: set[str] = set()
    # Act
    for root in ("templates", "apps"):
        for path in (REPO / root).rglob("*.html"):
            found.update(pattern.findall(path.read_text(encoding="utf-8")))
    # Assert
    assert found and found <= set(CLIENT_EVENTS), found


def test_verification_page_no_longer_double_counts_signup():
    # Arrange
    page = REPO / "apps/infra/auth_app/templates/auth_app/email_verification.html"
    # Act
    html = page.read_text(encoding="utf-8")
    # Assert
    assert re.search(r"umami\.track\(\s*['\"](sign_up|email_verified)", html) is None


def test_analytics_bundle_has_the_delegated_listener():
    # Arrange
    bundle = REPO / "static/shared/ts/utils/analytics.ts"
    # Act
    ts = bundle.read_text(encoding="utf-8")
    # Assert
    assert "[data-funnel-event]" in ts


# EOF
