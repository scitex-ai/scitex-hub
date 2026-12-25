"""The app-provided assistant prompt hook.

An app declares ``assistant_prompt`` (a dotted path to a provider) in its
manifest; on that app's pages the Hub uses the provider's text instead of the
generic page guide. Without a provider, or when the provider fails, the
generic guide applies, and a failure is logged with its traceback.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from apps.infra.llm_app.assistant.app_prompt import app_prompt
from apps.infra.llm_app.page_context import guide_prompt
from apps.infra.llm_app.views.chat_prompt import _build_system_prompt
from apps.infra.workspace_app.registry import (
    ModuleConfig,
    _manifest_to_module_config,
    get_module,
    register_module,
    unregister_module,
)

USER = SimpleNamespace(username="prompt-owner")
APP = "prompt-hook-demo"
PAGE = {"ctx_path": f"/apps/{APP}/", "ctx_title": "Demo"}
HERE = __name__


def echo_provider(request) -> str:
    """A provider that writes back what the Hub told it."""
    return f"demo text for {request.path} in {request.language}"


def silent_provider(request) -> str:
    """A provider that leaves the generic guide in place."""
    return ""


def broken_provider(request) -> str:
    """A provider with a bug."""
    raise RuntimeError("provider bug")


def wrong_type_provider(request):
    """A provider that returns something other than text."""
    return ["not", "text"]


def _register(provider: str):
    register_module(
        ModuleConfig(
            name=APP,
            label="Demo",
            app_name="demo_app",
            url=f"/apps/{APP}/",
            assistant_prompt=provider,
        )
    )


@pytest.fixture
def demo_app_registered(request):
    """The demo app, registered with the provider the test names."""
    _register(request.param)
    yield get_module(APP)
    unregister_module(APP)


def _generic_guide() -> str:
    return guide_prompt(PAGE, can_act=False, language="en", tools_listed=False)


@pytest.mark.parametrize(
    "demo_app_registered", [f"{HERE}.echo_provider"], indirect=True
)
def test_declared_provider_text_replaces_the_guide(demo_app_registered):
    # Arrange
    expected = f"demo text for /apps/{APP}/ in en"
    # Act
    prompt = _build_system_prompt(PAGE, USER, can_act=False, language="en")
    # Assert
    assert prompt == expected


@pytest.mark.parametrize(
    "demo_app_registered", [f"{HERE}:echo_provider"], indirect=True
)
def test_colon_form_provider_path_is_accepted(demo_app_registered):
    # Arrange
    expected = f"demo text for /apps/{APP}/ in ja"
    # Act
    prompt = app_prompt(PAGE, USER, language="ja", resolve_root=lambda c, u: None)
    # Assert
    assert prompt == expected


@pytest.mark.parametrize("demo_app_registered", [""], indirect=True)
def test_app_without_provider_gets_generic_guide(demo_app_registered):
    # Arrange
    expected = _generic_guide()
    # Act
    prompt = _build_system_prompt(PAGE, USER, can_act=False, language="en")
    # Assert
    assert prompt == expected


@pytest.mark.parametrize(
    "demo_app_registered",
    [
        f"{HERE}.silent_provider",
        f"{HERE}.broken_provider",
        f"{HERE}.wrong_type_provider",
        f"{HERE}.no_such_provider",
    ],
    indirect=True,
)
def test_empty_or_failing_provider_falls_back_to_guide(demo_app_registered):
    # Arrange
    expected = _generic_guide()
    # Act
    prompt = _build_system_prompt(PAGE, USER, can_act=False, language="en")
    # Assert
    assert prompt == expected


@pytest.mark.parametrize(
    "demo_app_registered", [f"{HERE}.broken_provider"], indirect=True
)
def test_failing_provider_is_logged_with_traceback(demo_app_registered, caplog):
    # Arrange
    caplog.set_level(logging.ERROR, logger="apps.infra.llm_app.assistant.app_prompt")
    # Act
    _build_system_prompt(PAGE, USER, can_act=False, language="en")
    # Assert
    assert [r.exc_info[1].args for r in caplog.records if r.exc_info] == [
        ("provider bug",)
    ]


def test_page_of_unregistered_app_gets_no_app_text():
    # Arrange
    page = {"ctx_path": "/apps/no-such-app-here/"}
    # Act
    prompt = app_prompt(page, USER, resolve_root=lambda c, u: None)
    # Assert
    assert prompt == ""


def test_manifest_assistant_prompt_key_reaches_module_config():
    # Arrange
    manifest = {
        "name": "manifest-demo",
        "label": "Manifest demo",
        "app_name": "manifest_demo",
        "assistant_prompt": "manifest_demo.ai.assistant_prompt",
    }
    # Act
    module = _manifest_to_module_config(manifest)
    # Assert
    assert module.assistant_prompt == "manifest_demo.ai.assistant_prompt"
