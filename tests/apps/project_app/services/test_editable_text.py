"""Editing a file in a web form keeps everything the form cannot show."""

import pytest
from django.urls import reverse

from apps.infra.project_app.services.editable_text import (
    NotEditable,
    read_editable,
    save_edited,
)

JAPANESE = "年齢,人数\r\n0歳,12\r\n".encode("cp932")


@pytest.mark.parametrize("act", [read_editable, lambda p: save_edited(p, "0,12")])
def test_a_japanese_legacy_file_is_refused(tmp_path, act):
    # Arrange
    path = tmp_path / "ages.csv"
    path.write_bytes(JAPANESE)
    # Act
    refusal = pytest.raises(NotEditable, act, path)
    # Assert
    assert "ages.csv" in str(refusal.value)


def test_a_refused_file_keeps_every_byte(tmp_path):
    # Arrange
    path = tmp_path / "ages.csv"
    path.write_bytes(JAPANESE)
    # Act
    pytest.raises(NotEditable, save_edited, path, "0,12")
    # Assert
    assert path.read_bytes() == JAPANESE


@pytest.mark.parametrize("original", [b"a\nb\n", b"a\r\nb\r\n", b"", "\ufeffé\n".encode()])
def test_an_unchanged_form_gives_back_the_very_file(tmp_path, original):
    # Arrange
    path = tmp_path / "note.txt"
    path.write_bytes(original)
    as_browsers_send_it = read_editable(path).replace("\r\n", "\n").replace("\n", "\r\n")
    # Act
    save_edited(path, as_browsers_send_it)
    # Assert
    assert path.read_bytes() == original
