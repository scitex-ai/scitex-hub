#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A redirect is checked like the address it came from (Scholar's search).

Two small servers on this machine play the two sides. One assertion per test
(STX-TQ007).
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from apps.workspace.scholar_app.services.network_jail import (
    EgressDenied,
    _capped_get,
    assert_public_url,
    jailed_get_internal,
)

pytestmark = pytest.mark.security


class _Server:
    """Answers ``/there`` with a text and everything else with a redirect."""

    def __init__(self):
        outer = self
        self.asked, self.target = [], "/there"

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.asked.append(self.path)
                there = self.path == "/there"
                self.send_response(200 if there else 302)
                if not there:
                    self.send_header("Location", outer.target)
                self.send_header("Content-Length", "2" if there else "0")
                self.end_headers()
                if there:
                    self.wfile.write(b"ok")

            def log_message(self, *args):
                """Quiet."""

        self.http = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.http.shutdown()
        self.thread.join()
        self.http.server_close()


@pytest.fixture
def server():
    one = _Server()
    yield one
    one.close()


def test_a_redirect_on_the_same_host_is_followed(server):
    # Arrange
    url = f"{server.url}/old"
    # Act
    answer = jailed_get_internal(url)
    # Assert
    assert answer.content == b"ok"


def test_an_internal_service_cannot_send_us_to_another_host(server):
    # Arrange
    server.target = server.url.replace("127.0.0.1", "localhost") + "/there"
    # Act
    refused = pytest.raises(EgressDenied)
    # Assert
    with refused:
        jailed_get_internal(f"{server.url}/old")


def test_a_public_source_cannot_send_us_inside(server):
    # Arrange
    server.target = f"{server.url}/there"
    # Act
    try:
        _capped_get(f"{server.url}/old", check_next=assert_public_url)
    except EgressDenied:
        pass
    # Assert
    assert server.asked == ["/old"]


def test_a_circle_ends(server):
    # Arrange
    server.target = "/old"
    # Act
    refused = pytest.raises(EgressDenied, match="redirects")
    # Assert
    with refused:
        jailed_get_internal(f"{server.url}/old")


# EOF
