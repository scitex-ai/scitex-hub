#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: apps/platform_app/services/scitex_bridge/bridge.py
"""
ScitexBridge: per-user, per-project gateway to the scitex Python package.

Each bridge instance is scoped to a single (user, project) pair.
It runs only the (module, function) pairs in ``ALLOWED_FUNCTIONS`` and
serializes results before returning them.

The bridge runs inside the Django process, as the service account, with no
sandbox and no spend gate. It therefore never reaches anything that takes a
filesystem path (``io``, ``session``, file-writing ``plt``/``writer`` calls)
and never changes the working directory. User code belongs in a compute job
(``compute.jobs.create``, ``POST /api/v1/compute/jobs``), which is metered
and isolated.
"""

from __future__ import annotations

import importlib
import logging
from typing import Any

from .serializer import serialize_result

logger = logging.getLogger(__name__)

# Modules that may never be reached through the bridge: they take filesystem
# paths or touch process state. Checked before the allowlist, so a pair added
# to ALLOWED_FUNCTIONS for one of these modules is still refused.
DENIED_MODULES = frozenset({"io", "session", "os", "path", "sh", "utils"})

# Exact (module, function) pairs the bridge may call. Only pure, path-free
# functions belong here. Empty: no first-party caller uses the bridge, and
# every in-process route to scitex is replaced by the metered /api/v1 surface.
ALLOWED_FUNCTIONS: frozenset[tuple[str, str]] = frozenset()

# Kept for callers that import the name; the module part of the allowlist.
ALLOWED_MODULES = frozenset(m for m, _ in ALLOWED_FUNCTIONS) - DENIED_MODULES


class ScitexBridgeError(Exception):
    """Raised when the bridge cannot fulfil a request."""


class ModuleProxy:
    """
    Thin proxy that binds a scitex module to a bridge instance.

    Allows attribute-style access:  proxy.describe(data)
    instead of:                     bridge.call("stats", "describe", data)
    """

    def __init__(self, bridge: "ScitexBridge", module_name: str) -> None:
        object.__setattr__(self, "_bridge", bridge)
        object.__setattr__(self, "_module_name", module_name)

    def __getattr__(self, function_name: str):
        bridge = object.__getattribute__(self, "_bridge")
        module_name = object.__getattribute__(self, "_module_name")

        def _caller(*args, **kwargs):
            return bridge.call(module_name, function_name, *args, **kwargs)

        return _caller


class ScitexBridge:
    """
    Gateway to public scitex APIs with per-user / per-project isolation.

    Parameters
    ----------
    project:
        Django Project instance (may be None for user-level operations).
    user:
        Django User instance. Must be authenticated.
    """

    def __init__(self, project=None, user=None) -> None:
        self._project = project
        self._user = user

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def call(self, module: str, function: str, *args: Any, **kwargs: Any) -> Any:
        """
        Call ``scitex.<module>.<function>(*args, **kwargs)``.

        Parameters
        ----------
        module, function:
            A pair listed in ``ALLOWED_FUNCTIONS``. Anything else is refused.

        Returns
        -------
        JSON-safe dict produced by ``serialize_result``.

        Raises
        ------
        ScitexBridgeError
            On access-policy violations or scitex-level errors.
        """
        self._validate_module(module)
        self._validate_function(function)
        self._validate_pair(module, function)

        scitex_module = self._import_module(module)
        func = self._resolve_function(scitex_module, module, function)

        try:
            raw = func(*args, **kwargs)
            return serialize_result(raw)
        except ScitexBridgeError:
            raise
        except Exception as exc:
            raise ScitexBridgeError(
                f"scitex.{module}.{function} raised {type(exc).__name__}: {exc}"
            ) from exc

    def get_module(self, module_name: str) -> ModuleProxy:
        """
        Return a proxy object for the given scitex module.

        The proxy supports attribute-style calls:
            proxy = bridge.get_module("stats")
            result = proxy.describe(data)
        """
        self._validate_module(module_name)
        return ModuleProxy(self, module_name)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_module(module: str) -> None:
        if module in DENIED_MODULES or module not in ALLOWED_MODULES:
            raise ScitexBridgeError(f"Module '{module}' is not allowed.")

    @staticmethod
    def _validate_pair(module: str, function: str) -> None:
        if (module, function) not in ALLOWED_FUNCTIONS:
            raise ScitexBridgeError(f"scitex.{module}.{function} is not allowed.")

    @staticmethod
    def _validate_function(function: str) -> None:
        if function.startswith("_"):
            raise ScitexBridgeError(
                f"Access to private/internal function '{function}' is not allowed."
            )

    @staticmethod
    def _import_module(module: str):
        try:
            return importlib.import_module(f"scitex.{module}")
        except ImportError as exc:
            raise ScitexBridgeError(
                f"scitex.{module} is not installed or not importable: {exc}"
            ) from exc

    @staticmethod
    def _resolve_function(scitex_module, module: str, function: str):
        func = getattr(scitex_module, function, None)
        if func is None or not callable(func):
            raise ScitexBridgeError(f"scitex.{module} has no callable '{function}'.")
        return func


# EOF
