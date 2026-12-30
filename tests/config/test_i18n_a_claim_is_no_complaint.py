"""A claim of a paper is 主張 in Japanese, never クレーム, which means a complaint."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPLAINT = "クレーム"


def _japanese_texts():
    yield ROOT / "locale/ja/LC_MESSAGES/django.po"
    for folder in ("apps", "templates"):
        yield from (ROOT / folder).rglob("*.html")


def test_no_japanese_text_calls_a_claim_a_complaint():
    # Arrange
    texts = _japanese_texts()
    # Act
    found = [
        str(path.relative_to(ROOT))
        for path in texts
        if COMPLAINT in path.read_text(encoding="utf-8")
    ]
    # Assert
    assert found == []
