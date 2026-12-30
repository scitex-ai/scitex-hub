"""Connector self-registration is OFF by default (settings_auth); the modules
that exercise it turn it on for their own tests only."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _connector_registration_on(request, settings):
    if "oauth_connectors" in request.node.module.__name__:
        settings.OAUTH_CONNECTOR_REGISTRATION_ENABLED = True
