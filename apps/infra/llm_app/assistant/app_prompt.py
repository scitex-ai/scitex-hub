"""App-provided assistant prompts: an app writes its own system text.

An app declares a prompt provider in its manifest::

    "assistant_prompt": "my_app._django.ai.assistant_prompt"

(a dotted path to a callable; ``package.module:callable`` works too). On a
page of that app the Hub calls the provider with an :class:`AppPromptRequest`
and uses the text it returns instead of the generic page guide. A provider
returns ``""`` to let the generic guide apply. The Hub names no app here: the
app is found from the page path through the workspace registry.

The text goes to the AI serving the turn. A provider that quotes project files
asks ``project_app.services.grades.check`` with the request's ``clearance``
first, and leaves out what that AI may not receive.

A provider that cannot be imported, raises, or returns something that is not
a string is logged with its traceback and the generic guide is used, so one
app's bug never takes the assistant down on its page.

The SciTeX skills index (:mod:`.skill_reader`: the page app's skill, and
FigRecipe's when figure tools are offered) follows: after the provider's
text, or, with no provider, as the app's text on its own (the chat views put
it after the generic guide, :func:`skill_text`).

Everything here is synchronous (the registry, ORM, files); the chat views
build the system text through ``sync_to_async``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from apps.infra.project_app.services.grades import lowest

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AppPromptRequest:
    """What a provider gets: who asks, from which page, about which project.

    ``project_root`` is the selected project's directory when the asking user
    owns it, else ``None``. ``context`` is the page context the browser sent.
    ``clearance`` is the highest material grade the AI may receive (the lowest
    unless said).
    """

    user: Any
    path: str
    project_root: Path | None
    language: str | None
    can_act: bool
    context: dict = field(default_factory=dict)
    clearance: str = field(default_factory=lowest)


def page_path(context: dict) -> str:
    """The page the request comes from (panel ``ctx_path`` or chat ``page``)."""
    path = context.get("ctx_path") or context.get("page") or ""
    return path if isinstance(path, str) else ""


def app_module(context: dict):
    """The registered workspace module whose pages the request comes from."""
    from apps.infra.workspace_app.registry import extract_module_from_path, get_module

    path = page_path(context).partition("?")[0]
    if not path.startswith("/"):
        return None
    # "/apps/x" is a page of the app at "/apps/x/" too.
    name = extract_module_from_path(path if path.endswith("/") else path + "/")
    return get_module(name) if name else None


def owned_project_root(context: dict, user) -> Path | None:
    """The selected project's root for its owner; ``None`` otherwise (sync, DB)."""
    from apps.infra.llm_app.views.chat_prompt import _owned_project_slug

    slug = _owned_project_slug(context.get("project_slug"), user.username)
    if not slug:
        return None
    try:
        from apps.infra.project_app.models import Project
        from apps.infra.project_app.services.filesystem.paths import (
            get_project_root_path,
        )

        project = Project.objects.filter(owner=user, slug=slug).first()
        if project is None:
            return None
        root = get_project_root_path(user, project)
        return Path(root) if root else None
    except Exception:
        logger.exception("assistant prompt: project root lookup failed")
        return None


def _import_provider(dotted: str) -> Callable:
    from django.utils.module_loading import import_string

    return import_string(dotted.replace(":", "."))


def skill_text(
    context: dict, *, namespaces: list[str] | None = None, compact: bool = False
) -> str:
    """The SciTeX skills section of the system text ("" = none).

    *namespaces*: those of the ``skill_read`` tool offered this turn
    (:func:`.skill_reader.reader_namespaces`); the index names the tool.
    Without it, the page app's own line only, naming no tool. *compact*: a
    destination with a small budget (``skill_budget.small_budget``).
    """
    from .skill_reader import page_namespace, skill_index

    if namespaces:
        return skill_index(namespaces, compact=compact)
    namespace = page_namespace(page_path(context))
    return skill_index([namespace], reader=False) if namespace else ""


def join_texts(*parts: str) -> str:
    """The non-empty parts, a blank line apart."""
    return "\n\n".join(p for p in parts if p)


def app_prompt(
    context: dict,
    user,
    *,
    language: str | None = None,
    can_act: bool = True,
    resolve_root: Callable[[dict, Any], Path | None] | None = None,
    skill_namespaces: list[str] | None = None,
    clearance: str | None = None,
) -> str:
    """The current app's own system text; ``""`` when it provides none.

    The provider's text, then the SciTeX skills section (:func:`skill_text`);
    without a provider, that section alone. *resolve_root* finds the selected
    project's root (default: the asking user's own project, from the
    database); *skill_namespaces* are the offered reader's.
    """
    return join_texts(
        provider_prompt(
            context,
            user,
            language=language,
            can_act=can_act,
            resolve_root=resolve_root,
            clearance=clearance,
        ),
        skill_text(context, namespaces=skill_namespaces),
    )


def provider_prompt(
    context: dict,
    user,
    *,
    language: str | None = None,
    can_act: bool = True,
    resolve_root: Callable[[dict, Any], Path | None] | None = None,
    clearance: str | None = None,
) -> str:
    """The text of the app's ``assistant_prompt`` provider; ``""`` without one."""
    resolve_root = resolve_root or owned_project_root
    module = app_module(context)
    dotted = getattr(module, "assistant_prompt", "") if module else ""
    if not dotted:
        return ""
    try:
        provider = _import_provider(dotted)
        text = provider(
            AppPromptRequest(
                user=user,
                path=page_path(context),
                project_root=resolve_root(context, user),
                language=language,
                can_act=can_act,
                context=context,
                clearance=clearance or lowest(),
            )
        )
    except Exception:
        logger.exception(
            "assistant prompt provider %s of app %r failed; using the generic guide",
            dotted,
            module.name,
        )
        return ""
    if not isinstance(text, str):
        logger.error(
            "assistant prompt provider %s of app %r returned %s, not str; "
            "using the generic guide",
            dotted,
            module.name,
            type(text).__name__,
        )
        return ""
    return text


# EOF
