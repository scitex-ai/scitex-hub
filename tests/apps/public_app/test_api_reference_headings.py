"""Every heading in the API reference sidebar has content after it."""

import re

import pytest
from django.test import Client

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("path", ["/docs/api/", "/docs/api/scitex-hub/"])
def test_no_sidebar_heading_is_empty(path):
    # Arrange
    client = Client()
    # Act
    html = client.get(path).content.decode()
    nav = re.search(r'<nav class="api-nav".*?</nav>', html, re.S).group(0)
    groups = re.findall(r'<div class="api-nav-group">(.*?)</div>', nav, re.S)
    # Assert
    assert groups
    for group in groups:
        assert "<h4>" in group
        assert re.search(r"<ul>.*?<li>.*?<a ", group, re.S), group


def test_getting_started_links_target_existing_anchors():
    # Arrange
    client = Client()
    page = client.get("/docs/api/scitex-hub/").content.decode()
    docs = client.get("/docs/web-api/").content.decode()
    # Act
    anchors = re.findall(r'href="[^"]*#(create-key|first-call|domain-call)"', page)
    # Assert
    assert len(anchors) == 3
    for a in anchors:
        assert f'id="{a}"' in docs
