"""POST /api/v1/hub/passwords/generate over real HTTP.

The API generates on the server and returns the values once. What these tests
hold, beyond the generation rules:

* the answer is ``Cache-Control: no-store``;
* a generated value reaches nothing that persists or prints: no log record at
  any level from any logger, nothing on stdout/stderr, and no row of any
  table (the error store and the usage ledger included).

The real URLconf, middleware, meter and database; nothing is replaced.
"""

from __future__ import annotations

import json
import logging

import pytest
from django.apps import apps as django_apps
from django.core import serializers
from django.core.cache import caches
from django.test import Client

from apps.workspace.tools_app.password import rules

API = "/api/v1/hub/passwords/generate"
RULES = rules()
CLASSES = {c["name"]: c["alphabet"] for c in RULES["classes"]}

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def fresh_rate_bucket(settings):
    """Each test starts with an empty per-IP bucket, wide enough for its calls."""
    settings.SCITEX_API_RATE_BUCKETS = {
        "public": {"per_minute": 1_000, "per_day": None}
    }
    caches["default"].clear()


def _post(body=None, **extra):
    return Client().post(
        API, json.dumps(body or {}), content_type="application/json", **extra
    )


def _data(body=None):
    return _post(body).json()["data"]


class _Records(logging.Handler):
    """Keeps every record that reaches the root logger, fully formatted."""

    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(self.format(record) + repr(record.__dict__))


@pytest.fixture
def every_log_record():
    root = logging.getLogger()
    handler = _Records()
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    yield handler.lines
    root.removeHandler(handler)
    root.setLevel(level)


def _every_row() -> str:
    return "".join(
        serializers.serialize("json", model.objects.all())
        for model in django_apps.get_models()
        if model._meta.managed and not model._meta.proxy
    )


def test_an_anonymous_caller_gets_a_password():
    # Arrange
    client = Client()
    # Act
    response = client.post(API)
    # Assert
    assert (response.status_code, len(response.json()["data"]["passwords"])) == (200, 1)


def test_the_answer_has_exactly_the_documented_fields():
    # Arrange
    expected = {"passwords", "entropy_bits", "length", "count", "classes"}
    # Act
    fields = set(_data())
    # Assert
    assert fields == expected


def test_the_defaults_are_32_characters_from_all_four_classes():
    # Arrange
    expected = (32, 1, ["lower", "upper", "digits", "symbols"])
    # Act
    data = _data()
    # Assert
    assert (len(data["passwords"][0]), data["count"], data["classes"]) == expected


def test_the_default_symbols_are_the_documented_five():
    # Arrange
    allowed = set("!@.?_")
    # Act
    used = {c for p in _data({"count": 10, "length": 128})["passwords"] for c in p}
    # Assert
    assert {c for c in used if not c.isalnum()} <= allowed


def test_every_requested_class_appears_in_every_password():
    # Arrange
    body = {"length": 8, "count": 10}
    # Act
    passwords = _data(body)["passwords"]
    # Assert
    assert all(any(c in a for c in p) for p in passwords for a in CLASSES.values())


def test_length_and_count_are_honoured():
    # Arrange
    body = {"length": 40, "count": 3}
    # Act
    passwords = _data(body)["passwords"]
    # Assert
    assert [len(p) for p in passwords] == [40, 40, 40]


def test_only_the_requested_classes_are_used():
    # Arrange
    body = {"classes": ["digits"], "length": 64}
    # Act
    password = _data(body)["passwords"][0]
    # Assert
    assert password.isdigit()


def test_only_the_allowed_symbols_are_used():
    # Arrange
    body = {"allowed_symbols": "-#", "length": 128, "count": 5}
    # Act
    used = {c for p in _data(body)["passwords"] for c in p}
    # Assert
    assert {c for c in used if not c.isalnum()} == {"-", "#"}


def test_look_alike_characters_are_left_out_on_request():
    # Arrange
    body = {"avoid_lookalikes": True, "length": 128, "count": 10}
    # Act
    used = {c for p in _data(body)["passwords"] for c in p}
    # Assert
    assert used & set(RULES["look_alike"]["characters"]) == set()


def test_entropy_is_reported_in_bits():
    # Arrange
    body = {"classes": ["digits"], "length": 10}
    # Act
    bits = _data(body)["entropy_bits"]
    # Assert
    assert bits == 33.2


def test_form_parameters_work_for_a_plain_curl():
    # Arrange
    client = Client()
    # Act
    response = client.post(API, {"length": "20", "count": "2"})
    # Assert
    assert [len(p) for p in response.json()["data"]["passwords"]] == [20, 20]


def test_two_calls_return_different_passwords():
    # Arrange
    first = _data()["passwords"][0]
    # Act
    second = _data()["passwords"][0]
    # Assert
    assert first != second


@pytest.mark.parametrize(
    "body",
    [
        {"length": 7},
        {"length": 129},
        {"count": 0},
        {"count": 11},
        {"classes": []},
        {"classes": ["emoji"]},
        {"classes": ["symbols"], "allowed_symbols": "abc"},
    ],
)
def test_a_value_outside_the_rules_is_a_400(body):
    # Arrange
    expected = (400, "api.invalid_parameter")
    # Act
    response = _post(body)
    # Assert
    assert (response.status_code, response.json()["code"]) == expected


def test_a_get_is_refused():
    # Arrange
    client = Client()
    # Act
    response = client.get(API)
    # Assert
    assert response.status_code == 405


def test_the_answer_is_never_cached():
    # Arrange
    client = Client()
    # Act
    response = client.post(API)
    # Assert
    assert response["Cache-Control"] == "no-store"


def test_an_anonymous_call_is_in_the_public_class():
    # Arrange
    client = Client()
    # Act
    response = client.post(API)
    # Assert
    assert response["SciTeX-Priority-Class"] == "public"


def test_an_anonymous_caller_is_rate_limited_per_address(settings):
    # Arrange
    settings.SCITEX_API_RATE_BUCKETS = {"public": {"per_minute": 2, "per_day": None}}
    client = Client()
    # Act
    statuses = [client.post(API).status_code for _ in range(3)]
    # Assert
    assert statuses == [200, 200, 429]


def test_an_anonymous_caller_is_rate_limited_per_hour(settings):
    # Arrange
    settings.SCITEX_API_RATE_BUCKETS = {
        "public": {"per_minute": None, "per_hour": 2, "per_day": None}
    }
    client = Client()
    # Act
    statuses = [client.post(API).status_code for _ in range(3)]
    # Assert
    assert statuses == [200, 200, 429]


def test_an_hourly_refusal_names_the_hourly_window(settings):
    # Arrange
    settings.SCITEX_API_RATE_BUCKETS = {
        "public": {"per_minute": None, "per_hour": 1, "per_day": None}
    }
    client = Client()
    client.post(API)
    # Act
    response = client.post(API)
    # Assert
    assert response["RateLimit"].startswith('"per_hour";r=0;')


def test_the_deployed_anonymous_allowance_is_60_an_hour():
    # Arrange
    from config.settings import settings_api_tier

    # Act
    bucket = settings_api_tier.SCITEX_API_RATE_BUCKETS["public"]
    # Assert
    assert bucket == {"per_minute": None, "per_hour": 60, "per_day": None}


def test_an_anonymous_call_logs_no_error(every_log_record, caplog):
    # Arrange
    caplog.set_level(logging.ERROR)
    # Act
    Client().post(API)
    # Assert
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []


def test_no_log_record_carries_a_generated_password(every_log_record):
    # Arrange
    passwords = _data({"count": 10})["passwords"]
    # Act
    logged = "\n".join(every_log_record)
    # Assert
    assert [p for p in passwords if p in logged] == []


def test_nothing_printed_carries_a_generated_password(capfd):
    # Arrange
    passwords = _data({"count": 10})["passwords"]
    # Act
    out, err = capfd.readouterr()
    # Assert
    assert [p for p in passwords if p in out + err] == []


def test_no_table_holds_a_generated_password():
    # Arrange
    passwords = _data({"count": 10})["passwords"]
    # Act
    stored = _every_row()
    # Assert
    assert [p for p in passwords if p in stored] == []


def test_a_failed_call_logs_no_password_either(every_log_record):
    # Arrange: the error path is where a body would be captured if anything
    # captured bodies; a good call first, then a refused one.
    passwords = _data({"count": 10})["passwords"]
    _post({"length": 7})
    # Act
    logged = "\n".join(every_log_record)
    # Assert
    assert [p for p in passwords if p in logged] == []


def test_the_usage_record_of_a_call_holds_sizes_not_content():
    # Arrange
    from apps.infra.spend_app.credits import meter

    seen = []
    original = meter.record_event

    def keep(event):
        seen.append(dict(event))
        return original(event)

    meter.record_event = keep
    try:
        # Act
        passwords = _data({"count": 10})["passwords"]
    finally:
        meter.record_event = original
    # Assert
    leaked = [p for p in passwords if p in json.dumps(seen, default=str)]
    assert (len(seen), leaked) == (1, [])


def test_the_operation_is_a_public_mcp_tool():
    # Arrange
    from config.urls import _mcp_endpoint as endpoint

    # Act
    tier = endpoint.tier_of("hub_passwords_generate")
    # Assert
    assert tier == "public"
