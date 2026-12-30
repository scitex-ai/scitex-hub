"""The header shared by the project pages has no empty bands on a phone.

At 390px the buttons (which do not shrink) and the description shared one row:
the description became 51px wide and 231px tall, with the buttons centred beside
it, so the first review ticket was far below the screen (2026-12-23).
"""

import re
from pathlib import Path

from django.conf import settings

CSS = (
    "apps/infra/project_app/static/project_app/css/repository/browse/"
    "container-header.css"
)


def _phone_rule(selector: str) -> str:
    css = (Path(settings.BASE_DIR) / CSS).read_text(encoding="utf-8")
    phone = css.split("@media (max-width: 768px)", 1)[1]
    return re.search(re.escape(selector) + r"\s*\{([^}]*)\}", phone).group(1)


def test_the_description_stands_below_the_buttons():
    # Arrange
    selector = ".repo-header-left + .repo-header-right"
    # Act
    rule = _phone_rule(selector)
    # Assert
    assert "flex-direction: column" in rule


def test_the_name_row_and_the_buttons_wrap():
    # Arrange
    selector = ".repo-header-left,\n  .repo-action-buttons"
    # Act
    rule = _phone_rule(selector)
    # Assert
    assert "flex-wrap: wrap" in rule
