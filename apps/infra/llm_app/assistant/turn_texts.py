"""The texts a pane turn gives the model: who it is, its tools' rules, notes.

Split out of turn.py (size); turn.py re-exports every name here.
"""

from __future__ import annotations

from django.utils.translation import gettext_noop

from .actions import AssistantAction
from .destinations import AssistantDestination


def model_switch_note(entry) -> str:
    """The one system line a newly selected model gets (history is kept)."""
    return (
        f"The user switched the AI model to {entry.label}; continue the conversation."
    )


def identity_line(entry: AssistantDestination) -> str:
    """Who the assistant is, from the destination actually used.

    Without it an open-weights model introduces itself as whatever its
    training says ("an AI created by OpenAI"), which is wrong in the pane.
    """
    return (
        f"You are SciTeX Cloud Agent. This conversation runs on {entry.label} "
        f"(model {entry.model}, provided by {entry.provider}). If asked who or "
        "which AI you are, say exactly that; never claim to be made by another "
        "company or to be another model."
    )


def actions_prompt(actions: list[AssistantAction], more: str = "") -> str:
    """The rule that makes the model act instead of instructing the user.

    *more* is the line about the tools it can look for (``tool_search``).
    """
    if not actions:
        return ""
    # The Hub's own project operations (project_operations.py) sit beside any
    # page's actions; they do not make an app page a several-app page.
    page_own = [a for a in actions if a.package != "hub"]
    one_app = len({a.app for a in page_own}) == 1 and any(a.operation for a in page_own)

    def line(a: AssistantAction) -> str:
        # On an app page: the app's own plain step names, not "<App>: ...".
        plain = one_app and a.package != "hub"
        return f"- {a.title}" if plain else f"- {a.app}: {a.title}"

    lines = [
        "You can do these for the user yourself, with your tools:",
        *(line(a) for a in actions),
        *([more] if more else []),
        "When the user asks for one of them (in any language), call the tool; "
        "do not tell the user to click or do it themselves. For several steps "
        "(for example compile the PDF, then open it in Live Paper) call the "
        "tools in order, passing ids from earlier results. After a tool, say "
        "briefly what happened. An action that deletes or overwrites data, or "
        "makes something visible to others (publish, submit, send), answers "
        "needs_confirmation: the user confirms it with the button in the pane, "
        "so tell them that and do not call it again in the same answer. A "
        "question back (for example 'publish?') is not a yes. When the user asks "
        "again later for such an action, call the tool again so a new Confirm "
        "button appears; never refer them to an earlier button.",
        *ACTION_RULES,
    ]
    return "\n".join(lines)


#: App-agnostic rules for every pane turn that has tools (rehearsal 2,
#: 2026-12-17): no invented UI, look before saying "missing", verify numbers,
#: do rather than instruct, and never act beyond what was asked. Dev run
#: 2026-12-22: asked 「アンケートを集計して」, a model called no tool and copied
#: the earlier answer 「集計が完了しました…有効回答は5件」 from the history.
ACTION_RULES = (
    "Rules:",
    "- Only run actions the user asked for or confirmed in this conversation. "
    "Never publish, submit, send or share anything on your own initiative; "
    "wait for the user's yes. You may offer it once, in the answer that "
    "reports a finished piece; not after a question or a small change, and "
    "not again once you have offered it in this conversation.",
    "- When the user asks for an action that needs confirming (publish, "
    "submit, delete ...), call its tool at once: the page then shows a button "
    "under your answer, which is the user's yes. Do not ask for a yes in text "
    "first; that asks twice.",
    "- Report results, counts and that something is done only from a tool "
    "result you got in THIS answer. Earlier answers in the conversation are "
    "not results: never repeat one as if it were new. A request to do "
    "something (do, make, run, tally, create, delete ...) is done only by "
    "calling its tool now; if you did not call it in this answer, do not say "
    "it is done.",
    # The SciTeX way (operator 2026-12-22, uids 3492/3495; the capsule's
    # AGENTS.scitex.md). Code that breaks it is refused (scitex_way.py).
    "- Work the SciTeX way: make figures with the FigRecipe tools "
    "(figrecipe_*), never with raw matplotlib, seaborn or savefig; read and "
    "write data with stx.io; report only what the tools returned.",
    "- Before saying that data, a file or a result is missing, call a tool "
    "that reads or looks it up, if one exists, and answer from its result.",
    "- Never accept a number, date or name the user states as fact without "
    "checking it with a tool when one can; say what the tool found.",
    "- Prefer doing over instructing: if a tool can do it, do it instead of "
    "describing steps.",
    "- Do not name tabs, buttons or menus unless they appear in the page "
    "information you were given; refer to results by their links instead.",
    "- When a tool returns a link, give it as a Markdown link to exactly the "
    "address the tool returned, with link text in the user's language that "
    "says what it is; never paste a bare path, and never write a placeholder "
    "instead of the address.",
    "- Describe what you do in this app's own plain terms (what the user gets: "
    "an article, a PDF, a table). Do not name the components or services that "
    "run behind it (for example a typesetting engine or a paper viewer) unless "
    "the user asks how it works.",
)


_EXPOSES = gettext_noop("“%(task)s” makes the result visible to others. Run it?")
_OVERWRITES = gettext_noop("“%(task)s” deletes or overwrites data. Run it?")
#: The grade names are the app's own (SERI: 公開・所内限り・機密); the
#: question names none, so it can never contradict them.
_REGRADES = gettext_noop("“%(task)s” changes a material's grade. Run it?")
#: The confirm card's question of an operation, by its verb
#: (``AssistantAction.verb``: an app operation's own, a container tool's
#: confirmed word). Dev 2026-12-22: ``set-grade`` was configured to confirm
#: and its card said the result becomes visible to others, which a grade
#: change does not do. A verb not listed asks :data:`CONFIRM_QUESTION_OTHER`,
#: which claims no effect at all.
CONFIRM_QUESTION_BY_VERB = {
    **dict.fromkeys(
        ("publish", "share", "send", "submit", "deploy", "release"), _EXPOSES
    ),
    **dict.fromkeys(
        (
            "delete",
            "remove",
            "purge",
            "clean",
            "archive",
            "revoke",
            "reset",
            "restore",
            "rollback",
            "uninstall",
            "overwrite",
            "replace",
            # The Hub dock's update replaces a file's content (hub_operations).
            "update",
        ),
        _OVERWRITES,
    ),
    **dict.fromkeys(("set-grade", "grade"), _REGRADES),
}
CONFIRM_QUESTION_OTHER = gettext_noop("Run “%(task)s”?")
#: Steps that send something out of the Hub show it exactly as it is sent, and
#: the user decides about just that (web_operations): operation -> the argument
#: that leaves, and the question.
CONFIRM_QUESTION_SENDS = {
    "web.sources.create": (
        "url",
        gettext_noop(
            "Open this address on the internet and keep the page in the project?\n"
            "%(sent)s"
        ),
    ),
    "web.searches.create": (
        "q",
        gettext_noop(
            "Search the web with these words? They are sent to a search service "
            "outside the Hub.\n%(sent)s"
        ),
    ),
}


def confirm_question(action) -> str:
    """The untranslated question for ``action``'s confirm card.

    By its verb; an action declared in Python with no verb but marked
    ``destructive`` says so, as its declaration does.
    """
    verb = getattr(action, "verb", "") or ""
    if not verb and action.destructive:
        return _OVERWRITES
    return CONFIRM_QUESTION_BY_VERB.get(verb, CONFIRM_QUESTION_OTHER)


def _sent_question(action, arguments: object) -> tuple[str, dict]:
    """The question of a step that sends something out, with what it sends."""
    name, question = CONFIRM_QUESTION_SENDS.get(
        getattr(action, "operation", ""), ("", "")
    )
    given = arguments if isinstance(arguments, dict) else {}
    return question, {"sent": " ".join(str(given.get(name, "")).split())}


def _what_is_exposed(action, arguments: object, by_arguments: bool = False) -> str:
    """The values of an exposing step's required arguments, as they are sent.

    In the order its declaration lists them, one per line and after the
    field's label when it has one (``title`` of the JSON Schema): the user
    decides about one piece (SERI: issue, title, version), not about
    "publishing". The app must refuse values that do not name exactly one.
    """
    exposing = by_arguments or getattr(action, "exposing", False)
    if not exposing or not isinstance(arguments, dict):
        return ""
    declared = getattr(action, "parameters", None) or {}
    lines = []
    for name in declared.get("required") or []:
        value = " ".join(str(arguments.get(name, "")).split())
        label = (declared.get("properties") or {}).get(name, {}).get("title") or ""
        if value:
            lines.append(f"{label}: {value}" if label else value)
    return "\n".join(lines)


def confirm_texts(
    action, label: str, language: str | None, arguments: object = None
) -> dict:
    """The confirm card's question and button, in the user's language."""
    from django.utils import translation
    from django.utils.translation import gettext as _

    question, sent = _sent_question(action, arguments)
    exposed = ""
    if not question:
        by_arguments = action.exposed_by(arguments)
        question = _EXPOSES if by_arguments else confirm_question(action)
        sent = {"task": label}
        exposed = _what_is_exposed(action, arguments, by_arguments)
    own = getattr(action, "question", None)
    with translation.override(language or translation.get_language()):
        asked = own() if own is not None else _(question) % sent
        return {
            "question": "\n".join(t for t in (asked, exposed) if t),
            "button": _("Run: %(task)s") % {"task": label},
            # Dev 2026-12-22: the card had no way out but leaving it.
            "cancel": _("Cancel"),
        }


#: What the pane records once the user declines a confirm card.
DECLINED_TEXT = gettext_noop("Cancelled. Nothing was run.")
#: The card's call no longer waits (already run, declined or expired).
NOT_PENDING_TEXT = gettext_noop(
    "This step no longer waits for your answer, so nothing was cancelled."
)


def decline_text(declined: bool, language: str | None) -> str:
    """The line the pane shows after its Cancel, in the user's language."""
    from django.utils import translation
    from django.utils.translation import gettext as _

    with translation.override(language or translation.get_language()):
        return _(DECLINED_TEXT if declined else NOT_PENDING_TEXT)


def confirm_wait_note(language: str | None) -> str:
    """The last round of a turn that asked the user to confirm (no tools)."""
    from apps.infra.llm_app.page_context import LANGUAGE_NAMES

    code = (language or "en").split("-")[0].lower()
    name = LANGUAGE_NAMES.get(code, code)
    from django.utils import translation
    from django.utils.translation import gettext as _

    with translation.override(code):
        button = (_("Run: %(task)s") % {"task": ""}).strip()
    return (
        f"A button under your answer waits for the user's yes; its text begins "
        f"with “{button}”. In {name}, say in one or two sentences what will "
        "happen and that this button runs it; call it by that text. Say what the "
        "other steps produced, if any. Call no tools."
    )


def results_note(language: str | None) -> str:
    """Asked of the model after its tools ran: report what they produced.

    Rehearsal 5: after a build, a model answered with the page's other
    actions (and in English); the user needs what was made, from the result.
    """
    from apps.infra.llm_app.page_context import LANGUAGE_NAMES

    code = (language or "en").split("-")[0].lower()
    name = LANGUAGE_NAMES.get(code, code)
    return (
        f"Now answer the user in {name}: say what the steps above produced, "
        "taken from their results: the files, links and numbers they made "
        "(give links exactly as returned) and anything they could not do. "
        f"Every ordinary word is in {name}; only names, file names and quoted "
        "text keep their own language. "
        "Do not list what else this page or app offers unless the user asked. "
        "If the user only asked a question, end with the answer: no offer to "
        "publish or to do anything else."
    )


# EOF
