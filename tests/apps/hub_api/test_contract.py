"""The `hub` dock passes the SDK contract test and is mounted at /api/v1/hub/."""

from __future__ import annotations

from pathlib import Path

from django.urls import resolve
from scitex_sdk.app.api_ops import operations
from scitex_sdk.app.api_verbs import DICT_RELPATH, read_verb_exceptions
from scitex_sdk.testing.api_contract import assert_contract

from apps.infra.hub_api import HUB_REF, PLUGIN

REPO = Path(__file__).resolve().parents[3]


def test_the_hub_dock_passes_the_sdk_contract():
    # Arrange
    exceptions = read_verb_exceptions(REPO / DICT_RELPATH)
    # Act
    failure = None
    try:
        assert_contract(PLUGIN, target=HUB_REF.target, verb_exceptions=exceptions)
    except AssertionError as exc:
        failure = str(exc)
    # Assert
    assert failure is None


def test_every_hub_operation_is_mounted_under_api_v1_hub():
    # Arrange
    ops = operations(PLUGIN)
    # Act
    names = {resolve(op.url.replace("{", "").replace("}", "")).url_name for op in ops}
    # Assert
    assert all(name.startswith("api-hub_") for name in names)


def test_operation_ids_are_package_resource_verb():
    # Arrange
    fragment = PLUGIN.openapi_fragment()
    # Act
    ids = sorted(
        op["operationId"] for item in fragment["paths"].values() for op in item.values()
    )
    # Assert
    assert ids == sorted(op.operation_id for op in operations(PLUGIN))
