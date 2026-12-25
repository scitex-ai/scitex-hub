#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/scitex_hub/_uptime/test__probe.py

"""The probe against a real local server: 200, 503, refused, TLS."""

from __future__ import annotations

import socket
import time

from scitex_hub._uptime import probe


def test_200_response_is_healthy(http_server):
    # Arrange
    url = http_server.url
    # Act
    result = probe(url, timeout_s=3)
    # Assert
    assert (result.ok, result.status, result.error) == (True, 200, None)


def test_probe_sends_exactly_one_request(http_server):
    # Arrange
    url = http_server.url
    # Act
    probe(url, timeout_s=3)
    # Assert
    assert http_server.hits == 1


def test_plain_http_carries_no_certificate_expiry(http_server):
    # Arrange
    url = http_server.url
    # Act
    result = probe(url, timeout_s=3)
    # Assert
    assert result.cert_not_after is None


def test_503_response_is_a_failure_naming_the_status(http_server):
    # Arrange
    http_server.status = 503
    # Act
    result = probe(http_server.url, timeout_s=3)
    # Assert
    assert (result.ok, result.status, "503" in result.error) == (False, 503, True)


def test_refused_connection_is_a_failed_result_not_an_exception():
    # Arrange
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()  # nothing listens on this port now
    # Act
    result = probe(f"http://127.0.0.1:{port}/healthz/", timeout_s=2)
    # Assert
    assert (result.ok, result.status, bool(result.error)) == (False, None, True)


def test_https_reads_certificate_expiry_from_the_same_request(https_server_factory):
    # Arrange
    server = https_server_factory(days=30)
    # Act
    result = probe(server.url, timeout_s=3, cafile=server.cafile)
    # Assert
    assert 29 < (result.cert_not_after - time.time()) / 86400 <= 30.01


def test_untrusted_certificate_is_a_failed_probe(https_server_factory):
    # Arrange
    server = https_server_factory(days=30)
    # Act
    result = probe(server.url, timeout_s=3)  # the system store does not trust it
    # Assert
    assert "TLS verification failed" in (result.error or "")


# EOF
