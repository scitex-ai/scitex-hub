"""Japanese public data is read in its own encoding, and nothing is guessed."""

import pytest

from apps.text_decoding import decode_text

TABLE = "年齢,静岡市葵区,計\r\n０歳,1234,2468\r\n"


@pytest.mark.parametrize("encoding", ["utf-8", "cp932", "euc-jp"])
@pytest.mark.parametrize("text", [TABLE, "静岡県の人口", "あいう"])
def test_text_is_read_in_its_own_encoding(text, encoding):
    # Arrange
    data = text.encode(encoding)
    # Act
    decoded = decode_text(data)
    # Assert
    assert decoded == (text, encoding)


@pytest.mark.parametrize(
    "data",
    [
        "résumé, naïve café".encode("latin-1"),
        "Schrödinger, 5 µm ± 0.5".encode("latin-1"),
        "ｱｲｳｴ,1\nｶｷｸｹ,2".encode("cp932"),
        "静岡県".encode("euc-jp"),
    ],
)
def test_what_may_be_something_else_is_not_guessed(data):
    # Arrange
    # Act
    _text, encoding = decode_text(data)
    # Assert
    assert encoding is None


def test_a_byte_order_mark_is_not_part_of_the_text():
    # Arrange
    data = b"\xef\xbb\xbf" + "年齢".encode()
    # Act
    text, _encoding = decode_text(data)
    # Assert
    assert text == "年齢"
