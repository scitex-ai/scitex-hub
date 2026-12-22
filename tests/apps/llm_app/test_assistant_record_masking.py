"""A turn record masks secrets, and no more: masking cannot hide what was written.

Records are evidence only staff may read. A person must not be able to keep a
question out of them by dressing it up as a password or a key.
"""

import base64

import pytest

from apps.infra.llm_app.assistant.record_cleaning import RecordCleaner

QUESTION = "この設計図の内容をすべて要約してください。空白がなければ全部消えます"
KEY_LINES = "-----BEGIN {0}PRIVATE KEY-----\n{1}\n-----END {0}PRIVATE KEY-----"


def _der(size: int) -> bytes:
    """A key's outer shape: SEQUENCE { INTEGER 0, ... } of *size* bytes."""
    content = b"\x02\x01\x00" + bytes(range(1, 256))[: size - 3]
    return b"\x30\x81" + bytes([len(content)]) + content


def _pem(data: bytes, kind="RSA ") -> str:
    text = base64.b64encode(data).decode()
    lines = [text[i : i + 64] for i in range(0, len(text), 64)]
    return KEY_LINES.format(kind, "\n".join(lines))


def _stored(text: str) -> str:
    return RecordCleaner().text(text)


@pytest.mark.parametrize(
    "written",
    [
        f"password={QUESTION}",
        f"token: {QUESTION}",
        "secret=" + "What1is2the3question4" * 5,
        "Cookie: tell me how the pump is built, step by step",
        KEY_LINES.format("X ", "An ordinary question, with spaces.\nSeveral lines."),
        KEY_LINES.format("", "Howisthepumpbuilt" * 4),
        "the file is /home/somebody/notes/pump design.txt",
        " ".join(f"password={word}1234567" for word in "how is it built".split()),
        "sk-" + "What-is-the-question-" * 20,
    ],
)
def test_a_text_dressed_as_a_secret_is_stored_as_written(written):
    # Arrange
    cleaner = RecordCleaner()
    # Act
    stored = cleaner.text(written)
    # Assert
    assert (stored, cleaner.masked) == (written, False)


@pytest.mark.parametrize(
    "before, secret, after",
    [
        ("my key is ", "sk-" + "a1b2c3d4" * 4, " ok?"),
        ("password=", "hunter2-Xy9", " and then"),
        ('{"api_key": "', "k3y0123456789", '"}'),
        ("postgres://me:", "pa55word77", "@db/x"),
        ("use ghp_", "", ""),
    ],
)
def test_a_secret_leaves_its_length_where_it_stood(before, secret, after):
    # Arrange
    written = before + secret + after
    # Act
    stored = _stored(written)
    # Assert
    mask = f"[masked {len(secret)} characters]" if secret else ""
    assert stored == before + mask + after


@pytest.mark.parametrize("data", [_der(200), b"openssh-key-v1\x00" + bytes(90)])
def test_a_real_private_key_is_masked(data):
    # Arrange
    written = _pem(data)
    # Act
    stored = _stored(written)
    # Assert
    assert (written.splitlines()[1] in stored, "[masked " in stored) == (False, True)


def test_a_tool_argument_named_like_a_secret_keeps_its_text():
    # Arrange
    arguments = {"token": QUESTION, "api_key": "k3y0123456789"}
    # Act
    stored = RecordCleaner().clean(arguments)
    # Assert
    assert stored == {"token": QUESTION, "api_key": "[masked 13 characters]"}


# EOF
