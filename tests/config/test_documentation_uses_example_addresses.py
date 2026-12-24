"""Documentation and sample configuration use addresses meant for examples.

192.0.2.x, 198.51.100.x and 203.0.113.x (RFC 5737) belong to nobody, so a reader
who copies one reaches no machine.
"""

import re
from pathlib import Path

import pytest

from tests.tracked_source import tracked_source_files

REPO = Path(__file__).resolve().parents[2]
#: An address of a private network. A whole network ("10.0.0.0/8") is a rule.
PRIVATE = re.compile(
    r"(?<![\d.])(?:192\.168|10\.\d{1,3}|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])|169\.254)"
    r"\.\d{1,3}\.\d{1,3}(?![\d./])"
)
PATTERNS = ("*.md", "*.rst", "deployment/*")
SKIP = ("deployment/.archive/",)


def _texts():
    for path in tracked_source_files(REPO, PATTERNS):
        name = path.relative_to(REPO).as_posix()
        if name.startswith(SKIP):
            continue
        try:
            yield name, path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue


@pytest.mark.parametrize("address", ["192.168.7.9", "10.1.2.3", "100.70.1.2"])
def test_an_address_of_a_private_network_is_recognised(address):
    # Arrange
    text = f"HostName {address}\n"
    # Act
    found = PRIVATE.findall(text)
    # Assert
    assert found == [address]


def test_no_document_or_sample_names_a_private_address():
    # Arrange
    texts = list(_texts())
    # Act
    found = [(name, hit) for name, text in texts for hit in PRIVATE.findall(text)]
    # Assert
    assert len(texts) > 100 and found == []
