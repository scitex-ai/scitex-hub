"""Every v1 call the shipped client makes exists in the server's descriptor.

``scitex_hub._v1.OPERATIONS_CALLED`` lists each operation id the client (CLI,
Python API, local MCP tools) calls and the inputs it may send; ``_v1.call``
refuses anything else. These tests hold that list against
``apps.infra.hub_api`` so the client cannot drift from the server again (it
once called ``/api/v1/projects/`` while the server served
``/api/v1/hub/projects``).
"""

from __future__ import annotations

from scitex_sdk.app.api_client import request_for
from scitex_sdk.app.api_ops import operations

from apps.infra.hub_api import PLUGIN
from scitex_hub._v1 import OPERATIONS_CALLED

SERVER = {op.operation_id: op for op in operations(PLUGIN)}


def _id_param(op) -> str:
    return op.id_param if op.is_item else ""


def _client_request(op_id: str) -> tuple[str, str]:
    op = SERVER[op_id]
    params = {_id_param(op): "X"} if op.is_item else {}
    method, path, _query, _body = request_for(op_id, params)
    return method, path


def test_every_called_operation_exists_on_the_server():
    # Arrange
    called = set(OPERATIONS_CALLED)

    # Act
    missing = sorted(called - set(SERVER))

    # Assert
    assert missing == []


def test_every_called_operation_has_the_servers_method_and_path():
    # Arrange
    called = sorted(OPERATIONS_CALLED)

    # Act
    mismatched = [
        op_id
        for op_id in called
        if _client_request(op_id)
        != (
            SERVER[op_id].method,
            SERVER[op_id].url.replace("{" + _id_param(SERVER[op_id]) + "}", "X"),
        )
    ]

    # Assert
    assert mismatched == []


def test_every_input_the_client_sends_is_declared_by_the_server():
    # Arrange
    def accepted(op) -> set[str]:
        names = {f.name for f in op.params}
        if op.is_item:
            names.add(op.id_param)
        if op.paginated:
            names |= {"limit", "cursor"}
        if op.project_scoped:
            names.add("project")
        return names

    # Act
    undeclared = {
        op_id: sorted(set(inputs) - accepted(SERVER[op_id]))
        for op_id, inputs in OPERATIONS_CALLED.items()
        if set(inputs) - accepted(SERVER[op_id])
    }

    # Assert
    assert undeclared == {}
