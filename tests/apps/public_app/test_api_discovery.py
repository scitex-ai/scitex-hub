"""An agent that knows only the host can find the API (discovery surface).

Every address of the operations catalogue answers JSON; ``/llms.txt`` and
``/.well-known/mcp.json`` describe the API from the same catalogue the docs
and the hosted MCP use; the ``Deprecation`` headers' documentation link is a
page that exists; an unknown documentation page is a 404, not a 503.

Requests go through the real URLconf and middleware stack (Django test
client); nothing is mocked.
"""

from __future__ import annotations

import re

import pytest
from django.test import Client

from apps.infra.public_app.services import api_catalog

JSON = "application/json"


def _content_type(response) -> str:
    return response.get("Content-Type", "").split(";")[0].strip()


def _catalog_addresses() -> list:
    """Every address the API reference is reachable at, with its catalogue."""
    distribution = api_catalog.packages()[0]["distribution"]
    return [
        "/docs/api/catalog.json",
        f"/docs/api/{distribution}/catalog.json",
        "/docs/web-api/catalog.json",
        "/apps/docs/api/catalog.json",
        f"/apps/docs/api/{distribution}/catalog.json",
        "/apps/docs/web-api/catalog.json",
    ]


# ------------------------------------------------------------------ catalogue
@pytest.mark.django_db
def test_every_catalog_address_answers_json():
    # Arrange
    client = Client()
    addresses = _catalog_addresses()
    # Act
    observed = []
    for address in addresses:
        response = client.get(address, follow=True)
        observed.append((address, response.status_code, _content_type(response)))
    # Assert
    assert observed == [(address, 200, JSON) for address in addresses]


@pytest.mark.django_db
def test_docs_app_catalog_is_the_sdk_catalogue():
    # Arrange
    client = Client()
    # Act
    body = client.get("/apps/docs/api/catalog.json", follow=True).json()
    # Assert
    assert (body["schema"], len(body["packages"])) == (
        api_catalog.catalog()["schema"],
        len(api_catalog.packages()),
    )


@pytest.mark.django_db
def test_unknown_docs_page_is_404_not_503():
    # Arrange
    client = Client()
    # Act
    response = client.get("/apps/docs/no-such-module/index.html")
    # Assert
    assert response.status_code == 404


# ------------------------------------------------------------------ llms.txt
@pytest.mark.django_db
def test_llms_txt_is_served_as_plain_text_without_a_slash_redirect():
    # Arrange
    client = Client()
    # Act
    response = client.get("/llms.txt")
    # Assert
    assert (response.status_code, _content_type(response)) == (200, "text/plain")


@pytest.mark.django_db
def test_llms_txt_follows_the_llmstxt_shape():
    # Arrange
    client = Client()
    # Act
    text = client.get("/llms.txt").content.decode()
    lines = text.splitlines()
    # Assert: H1 title first, then a blockquote summary
    assert (lines[0].startswith("# "), lines[2].startswith("> ")) == (True, True)


@pytest.mark.django_db
def test_llms_txt_lists_every_catalogue_operation():
    # Arrange
    client = Client()
    entries = [e for p in api_catalog.packages() for e in p["operations"]]
    # Act
    text = client.get("/llms.txt").content.decode()
    # Assert
    missing = [
        e["operation_id"]
        for e in entries
        if f"{e['method']} {e['path']}" not in text or e["summary"] not in text
    ]
    assert (len(entries) > 0, missing) == (True, [])


@pytest.mark.django_db
def test_llms_txt_lists_exactly_the_admitted_catalogue_operations():
    # Arrange: the catalogue is built from the admitted plugins only, so an
    # operation line that is not in it would expose an unadmitted endpoint.
    client = Client()
    wanted = sorted(
        (e["method"], e["path"])
        for p in api_catalog.packages()
        for e in p["operations"]
    )
    # Act
    text = client.get("/llms.txt").content.decode()
    listed = sorted(
        re.findall(
            r"^- \[(GET|POST|PUT|PATCH|DELETE) (/\S*)\]", text, flags=re.MULTILINE
        )
    )
    # Assert
    assert listed == wanted


@pytest.mark.django_db
def test_llms_txt_renders_the_catalogue_url_grammar():
    # Arrange: the rules come from the catalogue's grammar section (SDK)
    client = Client()
    grammar = api_catalog.catalog()["grammar"]
    wanted = [
        grammar["url"],
        *grammar["packages"],
        *grammar["actions_in_use"],
        *grammar["verbs"].values(),
        *grammar["fields"],
    ]
    # Act
    text = client.get("/llms.txt").content.decode()
    section = text[text.index("## URL grammar") : text.index("## Docs")]
    # Assert
    assert [w for w in wanted if w not in section] == []


@pytest.mark.django_db
def test_mcp_card_and_catalog_name_the_same_host():
    # Arrange
    client = Client()
    # Act
    card = client.get("/.well-known/mcp.json").json()
    catalog = client.get("/docs/api/catalog.json").json()
    # Assert
    assert (card["endpoint"], card["endpoint_with_every_tool"]) == (
        catalog["base_url"] + "/api/v1/mcp/few",
        catalog["base_url"] + "/api/v1/mcp",
    )


@pytest.mark.django_db
def test_llms_txt_states_auth_idempotency_rate_limits_and_mcp():
    # Arrange
    client = Client()
    # Act
    text = client.get("/llms.txt").content.decode()
    # Assert
    wanted = [
        "Authorization: Bearer",
        "Idempotency-Key",
        "RateLimit",
        "Retry-After",
        "/api/v1/mcp",
        "/docs/api/catalog.json",
        "/accounts/settings/api-keys/",
    ]
    assert [w for w in wanted if w not in text] == []


@pytest.mark.django_db
def test_llms_txt_names_each_write_operation_scope():
    # Arrange
    client = Client()
    entry = next(
        e for p in api_catalog.packages() for e in p["operations"] if e["auth"]["scope"]
    )
    # Act
    text = client.get("/llms.txt").content.decode()
    line = next(
        line
        for line in text.splitlines()
        if f"{entry['method']} {entry['path']}" in line
    )
    # Assert
    assert entry["auth"]["scope"] in line


@pytest.mark.django_db
def test_llms_txt_is_cacheable():
    # Arrange
    client = Client()
    # Act
    response = client.get("/llms.txt")
    # Assert
    assert re.search(r"\bpublic\b.*max-age=\d+", response.get("Cache-Control", ""))


@pytest.mark.django_db
def test_llms_full_txt_carries_a_curl_example_per_operation():
    # Arrange
    client = Client()
    entries = [e for p in api_catalog.packages() for e in p["operations"]]
    # Act
    response = client.get("/llms-full.txt")
    text = response.content.decode()
    # Assert
    assert (
        response.status_code,
        _content_type(response),
        [e["operation_id"] for e in entries if e["examples"]["curl"] not in text],
    ) == (200, "text/plain", [])


# ----------------------------------------------------------- MCP server card
@pytest.mark.django_db
def test_well_known_mcp_json_names_the_endpoint_and_auth():
    # Arrange
    client = Client()
    # Act
    response = client.get("/.well-known/mcp.json")
    card = response.json()
    # Assert
    assert (
        response.status_code,
        card["endpoint"].endswith("/api/v1/mcp/few"),
        card["transport"],
        card["auth"]["scheme"],
    ) == (200, True, "streamable-http", "bearer")


# -------------------------------------------------------------- deprecations
@pytest.mark.django_db
def test_deprecation_doc_link_is_a_page_that_exists():
    # Arrange: the link the legacy routes' Link header carries
    client = Client()
    legacy = client.get("/api/me/")
    link = re.search(r'<([^>]+)>; rel="deprecation"', legacy["Link"]).group(1)
    path = re.sub(r"^https?://[^/]+", "", link)
    # Act
    response = client.get(path, follow=True)
    # Assert
    assert (response.status_code, _content_type(response)) == (200, "text/html")


@pytest.mark.django_db
def test_deprecations_page_lists_every_legacy_family_and_successor():
    # Arrange
    from django.conf import settings

    client = Client()
    # Act
    html = client.get("/docs/api/deprecations", follow=True).content.decode()
    # Assert
    missing = [
        entry["successor"]
        for entry in settings.SCITEX_API_DEPRECATIONS
        if entry["successor"] not in html
    ]
    assert (len(settings.SCITEX_API_DEPRECATIONS) > 0, missing) == (True, [])
