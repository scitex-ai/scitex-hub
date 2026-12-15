"""The Web API Getting Started guide is the first thing on /docs/web-api/, and
every request it documents works as documented (audit M5, M6).

The curl commands are read out of the RENDERED page and executed against the
real URLconf with a real API key made by the same service as Settings > API
keys, so the docs and the routes cannot drift apart again. Nothing is mocked.
"""

from __future__ import annotations

import json
import re
import shlex
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urlsplit

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client

from apps.infra.accounts_app.models import APIKey
from apps.infra.accounts_app.services.api_scopes import DEFAULT_SCOPES

DOCS = "/docs/web-api/"
JSON_TYPES = ("application/json", "application/problem+json")


class _DocsPage(HTMLParser):
    """Collects the executable examples, nav links and section order."""

    def __init__(self):
        super().__init__()
        self.examples = []  # (expected_status, curl text)
        self.nav_links = []  # (href, visible text)
        self.section_ids = []  # ids inside <main>, in document order
        self._example = None
        self._link = None
        self._nav_depth = 0
        self._in_main = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "nav":
            self._nav_depth += 1
        if tag == "main" and "api-main" in (attrs.get("class") or ""):
            self._in_main = True
        if self._in_main and attrs.get("id"):
            self.section_ids.append(attrs["id"])
        if tag == "pre" and "data-api-example" in attrs:
            self._example = [int(attrs["data-expect-status"]), ""]
        if tag == "a" and self._nav_depth:
            self._link = [attrs.get("href", ""), ""]

    def handle_endtag(self, tag):
        if tag == "nav":
            self._nav_depth -= 1
        if tag == "main":
            self._in_main = False
        if tag == "pre" and self._example is not None:
            self.examples.append(tuple(self._example))
            self._example = None
        if tag == "a" and self._link is not None:
            self.nav_links.append((self._link[0], self._link[1].strip()))
            self._link = None

    def handle_data(self, data):
        if self._example is not None:
            self._example[1] += data
        if self._link is not None:
            self._link[1] += data


def _parse(html: str) -> _DocsPage:
    page = _DocsPage()
    page.feed(html)
    return page


def _curl(text: str, key: str) -> dict:
    """Parse one documented curl command into a Django test-client request."""
    argv = shlex.split(text.replace("\\\n", " ").replace("$SCITEX_API_KEY", key))
    assert argv[0] == "curl", text
    request = {"method": "GET", "headers": {}, "url": None, "body": None}
    args = iter(argv[1:])
    for arg in args:
        if arg == "-X":
            request["method"] = next(args)
        elif arg == "-H":
            name, value = next(args).split(":", 1)
            request["headers"][name.strip()] = value.strip()
        elif arg == "-d":
            request["body"] = next(args)
            if request["method"] == "GET":
                request["method"] = "POST"
        elif arg == "-i":
            continue
        else:
            request["url"] = arg
    return request


def _send(client: Client, request: dict):
    url = urlsplit(request["url"])
    assert (url.scheme, url.netloc) == ("http", "testserver"), (
        "examples must use the current host, not a hard-coded one: " + request["url"]
    )
    path = url.path + (f"?{url.query}" if url.query else "")
    headers = dict(request["headers"])
    content_type = headers.pop("Content-Type", "application/octet-stream")
    meta = {
        "HTTP_" + name.upper().replace("-", "_"): value
        for name, value in headers.items()
    }
    if request["method"] == "GET":
        return client.get(path, **meta)
    return client.generic(
        request["method"], path, request["body"] or "", content_type, **meta
    )


@pytest.fixture
def api_key(db):
    """A key as Settings > API keys creates it with the default scope."""
    cache.clear()  # the public search rate limit is per client IP
    user = User.objects.create_user(username="agent-customer", email="a@example.com")
    _, full_key = APIKey.create_key(
        user=user, name="first contact", scopes=list(DEFAULT_SCOPES)
    )
    yield full_key
    cache.clear()


@pytest.fixture
def docs_page(db):
    response = Client().get(DOCS)
    assert response.status_code == 200
    return _parse(response.content.decode())


def test_getting_started_opens_the_web_api_docs(docs_page):
    # Arrange
    ids = docs_page.section_ids
    # Act
    first = ids[0]
    # Assert
    assert (
        first,
        ids.index("getting-started") < ids.index("reference"),
        ids.index("reference") < ids.index("interface-architecture"),
    ) == ("getting-started", True, True)


def test_getting_started_lists_key_first_call_domain_call_and_mcp_in_order(
    docs_page,
):
    # Arrange
    steps = ["create-key", "first-call", "domain-call", "mcp"]
    # Act
    positions = [docs_page.section_ids.index(step) for step in steps]
    # Assert
    assert positions == sorted(positions)


def test_every_docs_nav_link_has_a_visible_label(docs_page):
    # Arrange
    links = docs_page.nav_links
    # Act
    unlabeled = [href for href, text in links if not text]
    # Assert
    assert (len(links) > 5, unlabeled) == (True, [])


def test_examples_use_the_requesting_host_not_production(db):
    # Arrange
    client = Client(HTTP_HOST="dev.example.org")
    # Act
    html = client.get(DOCS).content.decode()
    examples = _parse(html).examples
    origins = {
        (urlsplit(url).scheme, urlsplit(url).hostname)
        for _status, text in examples
        for url in [_curl(text, "unused")["url"]]
    }
    # Assert
    assert (bool(examples), origins) == (True, {("http", "dev.example.org")})


def test_every_documented_request_answers_json_with_the_documented_status(
    docs_page, api_key
):
    # Arrange
    client = Client()
    examples = docs_page.examples
    # Act
    observed, wanted = [], []
    for expected, text in examples:
        response = _send(client, _curl(text, api_key))
        content_type = response.get("Content-Type", "").split(";")[0]
        command = " ".join(text.split()[:3])
        observed.append((command, response.status_code, content_type in JSON_TYPES))
        wanted.append((command, expected, True))
    # Assert
    assert (len(examples) >= 4, observed) == (True, wanted)


def test_documented_whoami_names_the_key_owner(docs_page, api_key):
    # Arrange
    text = next(t for s, t in docs_page.examples if "/users/me" in t and s == 200)
    # Act
    me = _send(Client(), _curl(text, api_key)).json()["data"]
    # Assert
    assert (me["username"], me["credential"]["via"]) == ("agent-customer", "token")


def test_documented_unauthenticated_call_is_problem_json_401(docs_page):
    # Arrange
    text = next(t for s, t in docs_page.examples if s == 401)
    # Act
    response = _send(Client(), _curl(text, "unused"))
    # Assert
    assert (
        response.status_code,
        response["Content-Type"].split(";")[0],
        response.json()["status"],
    ) == (401, "application/problem+json", 401)


def test_documented_mcp_call_lists_tools_for_the_default_key(docs_page, api_key):
    # Arrange
    text = next(t for _s, t in docs_page.examples if "/api/v1/mcp" in t)
    # Act
    body = json.loads(_send(Client(), _curl(text, api_key)).content)
    # Assert
    assert isinstance(body["result"]["tools"], list)


def _client_section(html: str) -> str:
    section = html[html.index('id="clients"') : html.index('id="mcp"')]
    return unescape(re.sub(r"<[^>]+>", "", section))


def _documented_client_reads(section: str) -> list:
    """Operation ids the Python client and the CLI example call with no inputs."""
    python = re.findall(r'api\.call\("([a-z0-9.-]+)"\)', section)
    cli = re.findall(r"scitex-sdk api call ([a-z0-9.-]+)\s*$", section, re.M)
    return python + cli


def test_documented_client_calls_answer_as_documented(db, api_key):
    """The SDK client resolves each documented call from this host's own
    catalogue (the declared method and path), and the request it would send
    answers 200 for the default key: ``hub.users.me`` is a GET, not a POST."""
    # Arrange
    from scitex_sdk.app.api_catalog import entries_by_id
    from scitex_sdk.app.api_client import request_for

    client = Client()
    section = _client_section(client.get(DOCS).content.decode())
    catalog = entries_by_id(client.get("/docs/api/catalog.json").json())
    operation_ids = _documented_client_reads(section)
    # Act
    observed = []
    for operation_id in operation_ids:
        method, path, query, _body = request_for(operation_id, {}, catalog)
        response = client.generic(method, path, HTTP_AUTHORIZATION=f"Bearer {api_key}")
        observed.append((operation_id, method, response.status_code))
    # Assert
    assert observed == [
        ("hub.users.me", "GET", 200),
        ("hub.users.me", "GET", 200),
    ]


def test_api_keys_settings_page_links_to_getting_started(db):
    # Arrange
    user = User.objects.create_user(username="key-owner", password="pw-123456789")
    client = Client()
    client.force_login(user)
    # Act
    html = client.get("/accounts/settings/api-keys/").content.decode()
    # Assert
    assert re.search(
        r'<a href="/docs/web-api/#getting-started" class="btn[^"]*"', html
    ), "styled link to the Getting Started anchor"


class _WriteExamples(HTMLParser):
    """The documented write requests (``<pre data-api-write-example>``)."""

    def __init__(self):
        super().__init__()
        self.examples = []
        self._example = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "pre" and "data-api-write-example" in attrs:
            self._example = [int(attrs["data-expect-status"]), ""]

    def handle_endtag(self, tag):
        if tag == "pre" and self._example is not None:
            self.examples.append(tuple(self._example))
            self._example = None

    def handle_data(self, data):
        if self._example is not None:
            self._example[1] += data


@pytest.fixture
def write_key(db):
    """A key with the write permission the guide tells the reader to tick."""
    user = User.objects.create_user(username="agent-writer", email="w@example.com")
    _, full_key = APIKey.create_key(
        user=user, name="writer", scopes=[*DEFAULT_SCOPES, "hub:projects:write"]
    )
    return full_key


@pytest.fixture
def write_example(db):
    parser = _WriteExamples()
    parser.feed(Client().get(DOCS).content.decode())
    assert len(parser.examples) == 1
    return parser.examples[0]


def test_documented_write_sends_an_idempotency_key(write_example):
    # Arrange
    _status, text = write_example
    # Act
    headers = _curl(text, "unused")["headers"]
    # Assert
    assert headers.get("Idempotency-Key")


def test_documented_write_answers_the_documented_status(write_example, write_key):
    # Arrange
    expected, text = write_example
    # Act
    response = _send(Client(), _curl(text, write_key))
    # Assert
    assert (response.status_code, response.json()["data"]["handle"]) == (
        expected,
        "agent-writer/my-first-project",
    )


def test_documented_write_replays_and_refuses_a_changed_body(write_example, write_key):
    # Arrange
    _expected, text = write_example
    request = _curl(text, write_key)
    client = Client()
    first = _send(client, request)
    # Act
    replay = _send(client, request)
    changed = _send(client, {**request, "body": '{"name": "another-project"}'})
    # Assert
    assert (
        replay.status_code,
        replay.get("Idempotent-Replayed"),
        replay.json() == first.json(),
        changed.status_code,
    ) == (first.status_code, "true", True, 409)


def test_documented_write_without_the_header_is_refused(write_example, write_key):
    # Arrange
    _expected, text = write_example
    request = _curl(text, write_key)
    headers = {k: v for k, v in request["headers"].items() if k != "Idempotency-Key"}
    # Act
    response = _send(Client(), {**request, "headers": headers})
    # Assert
    assert response.status_code == 400


def test_getting_started_does_not_ask_for_an_mcp_scope(db):
    # Arrange
    html = Client().get(DOCS).content.decode()
    section = html[html.index('id="create-key"') : html.index('id="first-call"')]
    # Act
    asks = "MCP tools" in section
    # Assert
    assert asks is False
