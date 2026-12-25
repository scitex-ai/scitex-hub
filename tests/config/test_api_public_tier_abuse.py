#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Abuse controls of the anonymous public tier, over REST and hosted MCP.

Anonymous callers need no key (contract section 12), so the controls that bound
them are tested here end to end, with the hub's real hooks: the per-IP rate
buckets (SCITEX_API_RATE_LIMITER), the per-call input cap of the limits
profile, the credit ledger as meter, and refusals of everything outside the
public tier. Each must hold on BOTH transports.
"""

from __future__ import annotations

import json

from django.core.cache import caches
from django.test import Client, TestCase, override_settings

from apps.infra.spend_app.credit_models import CreditEntry
from tests.config import _public_tier_leaf as leaf

MCP = "/api/v1/mcp-probe"
ACCEPT = "application/json, text/event-stream"
HOOKS = dict(
    ROOT_URLCONF="tests.config._public_tier_leaf",
    SCITEX_API_PUBLIC_TIER=leaf.TIER,
    SCITEX_API_RATE_BUCKETS={"public": {"per_minute": 2, "per_day": 100}},
)
BIG = list(range(60_000))  # > 256 KiB as JSON: over the light profile's input cap


def _rest(path, body, ip="203.0.113.10"):
    return Client().post(
        path,
        json.dumps(body),
        content_type="application/json",
        REMOTE_ADDR=ip,
        HTTP_IDEMPOTENCY_KEY="abuse-" + ip,
    )


def _tool(name, arguments, ip="203.0.113.10"):
    message = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    response = Client().post(
        MCP,
        json.dumps(message),
        content_type="application/json",
        HTTP_ACCEPT=ACCEPT,
        REMOTE_ADDR=ip,
    )
    return response.status_code, response.json()


def _problem(payload):
    result = payload.get("result") or {}
    return (result.get("structuredContent") or {}).get("code")


class AnonymousAbuseControlsTest(TestCase):
    def setUp(self):
        overrides = override_settings(**HOOKS)
        overrides.enable()
        self.addCleanup(overrides.disable)
        caches["default"].clear()

    # ---------------------------------------------------- per-IP rate limits

    def test_rest_anonymous_calls_are_rate_limited_per_ip(self):
        # Arrange
        for _ in range(2):
            _rest("/api/v1/probe/sums/run", {"values": [1]})
        # Act
        response = _rest("/api/v1/probe/sums/run", {"values": [1]})
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            429,
            "api.rate_limited",
        )

    def test_rest_rate_limits_do_not_spill_onto_another_ip(self):
        # Arrange
        for _ in range(3):
            _rest("/api/v1/probe/sums/run", {"values": [1]})
        # Act
        response = _rest("/api/v1/probe/sums/run", {"values": [1]}, ip="198.51.100.20")
        # Assert
        assert response.status_code == 200

    def test_mcp_anonymous_calls_are_rate_limited_per_ip(self):
        # Arrange
        for _ in range(2):
            _tool("probe_sums_run", {"values": [1]})
        # Act
        _status, payload = _tool("probe_sums_run", {"values": [1]})
        # Assert
        assert _problem(payload) == "api.rate_limited"

    def test_mcp_rate_limits_do_not_spill_onto_another_ip(self):
        # Arrange
        for _ in range(3):
            _tool("probe_sums_run", {"values": [1]})
        # Act
        _status, payload = _tool("probe_sums_run", {"values": [1]}, ip="198.51.100.21")
        # Assert
        assert payload["result"]["isError"] is False

    # ---------------------------------------------------- per-call input cap

    def test_rest_anonymous_input_over_the_profile_is_a_413(self):
        # Arrange
        body = {"values": BIG}
        # Act
        response = _rest("/api/v1/probe/sums/run", body)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            413,
            "api.request_too_large",
        )

    def test_mcp_anonymous_input_over_the_profile_is_refused(self):
        # Arrange
        arguments = {"values": BIG}
        # Act
        _status, payload = _tool("probe_sums_run", arguments)
        # Assert
        assert _problem(payload) == "api.request_too_large"

    # ---------------------------------------------------- metering

    def test_rest_anonymous_usage_is_booked_with_its_measured_time(self):
        # Arrange
        _rest("/api/v1/probe/sums/run", {"values": [1, 2]})
        # Act
        entry = CreditEntry.objects.get(
            kind=CreditEntry.Kind.PROMOTION, operation_id="probe.sums.run"
        )
        # Assert
        assert (entry.usage_kind, entry.detail["priority_class"]) == (
            "public_compute",
            "public",
        )

    def test_mcp_anonymous_usage_is_booked_like_rest(self):
        # Arrange
        _tool("probe_sums_run", {"values": [1, 2]})
        # Act
        booked = CreditEntry.objects.filter(
            kind=CreditEntry.Kind.PROMOTION,
            usage_kind="public_compute",
            operation_id="probe.sums.run",
        ).count()
        # Assert
        assert booked == 1

    # ---------------------------------------------------- outside the tier

    def test_rest_member_operation_is_a_401_for_anonymous_callers(self):
        # Arrange
        body = {"values": [1]}
        # Act
        response = _rest("/api/v1/probe/batches/run", body)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            401,
            "api.unauthenticated",
        )

    def test_mcp_member_tool_is_an_auth_error_not_a_500(self):
        # Arrange
        arguments = {"values": [1]}
        # Act
        status, payload = _tool("probe_batches_run", arguments)
        # Assert
        assert (status, payload["result"]["structuredContent"]["status"]) == (
            200,
            403,
        )

    def test_mcp_key_only_tool_says_a_key_is_required(self):
        # Arrange
        arguments = {"values": [1]}
        # Act
        _status, payload = _tool("probe_renders_create", arguments)
        # Assert
        assert _problem(payload) == "api.key_required"
