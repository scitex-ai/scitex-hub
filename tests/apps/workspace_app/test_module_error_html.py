"""Unknown-module responses display supplied labels as inert text."""

from html.parser import HTMLParser
from types import SimpleNamespace

import pytest
from django.test import RequestFactory

from apps.infra.workspace_app.views import workspace_module_content


class _ResponseMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.text = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)

    def handle_data(self, data):
        self.text.append(data)


@pytest.mark.parametrize("prefix", ["unknown-", "dev__"])
@pytest.mark.parametrize("payload", ['<img src=x onerror="alert(1)">', "missing-module"])
def test_unknown_module_label_is_text_not_executable_html(prefix, payload):
    # Arrange: an authenticated component request; no ORM or container call.
    request = RequestFactory().get("/workspace/module/", HTTP_X_WORKSPACE_SHELL="1")
    request.user = SimpleNamespace(is_authenticated=True)

    # Act: exercise both actual missing-module routes, then parse their HTML.
    response = workspace_module_content(request, prefix + payload)
    markup = _ResponseMarkup()
    markup.feed(response.content.decode())

    # Assert: the whole label is visible, without introducing an HTML element.
    assert (response.status_code, markup.tags, payload in "".join(markup.text)) == (
        404,
        [],
        True,
    )
