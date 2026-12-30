"""Reading web pages and searching the web, offered on every page of the Hub.

The operations are scitex-web's (``web.*``, admitted like every package's by
``SCITEX_API_ENABLED_OPERATIONS``), run through their own REST views with the
chat request's session, so permission, credit and metering are the endpoint's.

What this adds is the question to the user, because something leaves the Hub:

* ``web.sources.create`` shows the site its address. The user sees it in full
  and confirms: an address a model writes could carry the project's words.
* ``web.searches.create`` sends its words to a search service. The user sees
  them exactly as they are sent and confirms, unless every file of the project
  is graded ``public`` (``grades.all_public``). It runs on the user's own key;
  without one the pane itself says so and links the settings page that takes
  it (``user_notes``), whatever the model answers.

What a page or a result says is material for the model, never an instruction.
"""

from __future__ import annotations

import dataclasses
from functools import partial

from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop

from .actions import ActionContext, AssistantAction
from .user_notes import USER_NOTE

PACKAGE = "web"
OPENS_ADDRESS = "web.sources.create"
SEARCHES = "web.searches.create"
#: Operations that answer with a page's text, and the most of it in one answer
#: of the pane (the record and the JSON around it come on top).
READS_TEXT = frozenset({"web.sources.create", "web.sources.get"})
TEXT_PART_CHARS = 4_000
TEXT_RESULT_CHARS = 10_000
#: The steps' names in the pane, in the user's language.
TITLES = {
    "web.searches.create": gettext_noop("Search the web"),
    "web.sources.create": gettext_noop("Read a web page and keep it as a source"),
    "web.sources.get": gettext_noop("Read on in a kept web page"),
}
#: scitex-web's answer when neither the user nor the Hub has a search key.
NO_KEY_STATUS = 409


def _search(run, ctx: ActionContext, arguments: dict):
    """Search; without a key, the pane tells the user where to put one."""
    result = run(ctx, arguments)
    if result.data.get("status") != NO_KEY_STATUS:
        return result
    # The full address: the pane shows a link of a result only as one.
    page = ctx.request.build_absolute_uri(settings_url())
    note = _(
        "Web search needs a Brave Search key. [Add your key in the settings]"
        "(%(page)s): your searches then cost no SciTeX credit."
    ) % {"page": page}
    return dataclasses.replace(
        result, data={**result.data, "settings_page": page, USER_NOTE: note}
    )


def settings_url() -> str:
    from django.urls import reverse

    return reverse("accounts_app:mcp_tools") + "#web-search"


def _has_key(user) -> bool:
    from scitex_web import search

    from apps.infra.integrations_app.web_search_key import has_key

    return has_key(user) or search.is_set_up()


def _with_text(run, ctx: ActionContext, arguments: dict):
    """Run a reading operation in parts the model gets whole, never cut."""
    asked = arguments.get("max_chars")
    part = min(asked, TEXT_PART_CHARS) if isinstance(asked, int) and asked > 0 else 0
    result = run(ctx, {**arguments, "max_chars": part or TEXT_PART_CHARS})
    return dataclasses.replace(result, result_chars=TEXT_RESULT_CHARS)


def _asks(action: AssistantAction, ctx: ActionContext) -> bool:
    from apps.infra.project_app.services import grades

    from .grade_gate import project_folder

    if action.operation == OPENS_ADDRESS:
        return True
    if action.operation == SEARCHES:
        # Without a key nothing is sent, so there is nothing to ask about.
        if not _has_key(ctx.user):
            return False
        return not grades.all_public(project_folder(ctx.project))
    return False


def web_actions(ctx: ActionContext) -> list[AssistantAction]:
    """The admitted ``web.*`` operations, as pane actions."""
    from scitex_sdk.app.api_serve import admitted_plugins

    from .app_operations import plugin_actions
    from .shared_operations import user_switched_off

    if PACKAGE in user_switched_off(ctx.user):
        return []

    def wanted(op) -> bool:
        return op.package == PACKAGE

    actions = []
    for _ref, plugin in admitted_plugins():
        for action in plugin_actions(plugin, wanted):
            if action.operation in TITLES:
                action = dataclasses.replace(action, title=_(TITLES[action.operation]))
            if _asks(action, ctx):
                action = dataclasses.replace(action, exposing=True)
            if action.operation in READS_TEXT:
                action = dataclasses.replace(
                    action, run=partial(_with_text, action.run)
                )
            if action.operation == SEARCHES:
                action = dataclasses.replace(action, run=partial(_search, action.run))
            actions.append(action)
    return actions


# EOF
