"""The load-error bar must know whether loading a page again repeats a form."""

import pytest
from django.template.loader import render_to_string
from django.test import RequestFactory


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_the_page_says_how_it_was_requested(method):
    # Arrange
    request = RequestFactory().generic(method, "/any/")
    # Act
    html = render_to_string(
        "global_base_partials/load_error_bootstrap.html", {"request": request}
    )
    # Assert
    assert f'data-method="{method}"' in html
