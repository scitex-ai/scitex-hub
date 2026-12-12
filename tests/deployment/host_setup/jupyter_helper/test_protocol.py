"""The wire protocol refuses anything outside the closed schema."""

from __future__ import annotations

import json

import pytest
from scitex_jupyter_helper.protocol import (
    MAX_REQUEST_BYTES,
    ProtocolError,
    parse_request,
)

SID = "0b3f6f7e-1a2b-4c3d-8e9f-0123456789ab"
TOKEN = "A" * 43


def _submit(**overrides) -> dict:
    req = {
        "verb": "submit",
        "service_id": SID,
        "project_id": 7,
        "uid": 20001,
        "token": TOKEN,
        "mode": "rw",
        "cpus": 2,
        "mem_gb": 4,
        "time_min": 59,
    }
    req.update(overrides)
    return req


def _code(obj) -> str:
    raw = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
    with pytest.raises(ProtocolError) as info:
        parse_request(raw)
    return info.value.code


def test_a_valid_submit_parses_with_every_field():
    # Arrange
    raw = json.dumps(_submit()).encode()
    # Act
    verb, fields = parse_request(raw)
    # Assert
    assert (verb, fields["uid"], fields["mode"]) == ("submit", 20001, "rw")


@pytest.mark.parametrize("field", ["uid", "token", "service_id", "project_id", "mode"])
def test_a_missing_field_is_refused(field):
    # Arrange
    req = _submit()
    del req[field]
    # Act
    code = _code(req)
    # Assert
    assert code == "missing_field"


@pytest.mark.parametrize(
    "extra", [{"path": "/etc"}, {"script": "id"}, {"job_id": "1"}, {"gid": 0}]
)
def test_an_unknown_field_is_refused(extra):
    # Arrange
    req = _submit(**extra)
    # Act
    code = _code(req)
    # Assert
    assert code == "unknown_field"


@pytest.mark.parametrize(
    "field, value",
    [
        ("uid", "20001"),
        ("uid", True),
        ("uid", -1),
        ("uid", 2**31),
        ("uid", 1.5),
        ("token", "short"),
        ("token", "A" * 42 + "/"),
        ("token", "A" * 42 + "\n"),
        ("mode", "rwx"),
        ("service_id", "not-a-uuid"),
        ("service_id", SID.upper()),
        ("cpus", None),
    ],
)
def test_a_wrong_type_or_format_is_refused(field, value):
    # Arrange
    req = _submit(**{field: value})
    # Act
    code = _code(req)
    # Assert
    assert code == "bad_field"


@pytest.mark.parametrize("name", ["..", ".", ".hidden", "a/b", "a\\b", "", "x" * 101])
def test_owner_and_slug_cannot_leave_their_path_component(name):
    # Arrange
    req = {
        "verb": "ensure_project",
        "project_id": 1,
        "gid": 1_000_001,
        "owner": name,
        "slug": "eeg",
        "relabel": False,
    }
    # Act
    code = _code(req)
    # Assert
    assert code == "bad_field"


@pytest.mark.parametrize(
    "raw, expected",
    [
        (b"x" * (MAX_REQUEST_BYTES + 1), "too_large"),
        (b"\xff\xfe", "bad_encoding"),
        (b'{"verb": "health"\x00}', "bad_encoding"),
        (b"[1, 2]", "bad_json"),
        (b"{not json", "bad_json"),
        (b'{"verb": "shell"}', "unknown_verb"),
        (b'{"uid": 1}', "unknown_verb"),
    ],
)
def test_malformed_input_is_refused_with_a_code(raw, expected):
    # Arrange
    # Act
    code = _code(raw)
    # Assert
    assert code == expected



def test_kill_all_takes_no_fields():
    # Arrange
    raw = json.dumps({"verb": "kill_all", "uid": 1}).encode()
    # Act
    code = _code(raw)
    # Assert
    assert code == "unknown_field"
