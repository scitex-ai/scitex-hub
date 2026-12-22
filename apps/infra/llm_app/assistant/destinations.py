"""The AI destinations a user may pick in the assistant pane.

The list is configuration, never code (operator, 2026-12-16: "switch the model
at any time, e.g. Qwen on TSUBAME in prod, Groq on dev"):

* the SDK's configured destination (``SCITEX_APP_LLM_PROVIDER`` / ``_MODEL`` /
  ``_API_BASE`` / ``_API_KEY``) comes first when it is set, as before;
* ``SCITEX_HUB_ASSISTANT_DESTINATIONS`` adds more, as a JSON list::

    [{"label": "Qwen · TSUBAME", "provider": "TSUBAME", "model": "qwen3",
      "api_base": "https://.../v1", "api_key_env": "SCITEX_HUB_TSUBAME_API_KEY",
      "tools": true}]

A key is never written into that list: ``api_key_env`` names the environment
variable that holds it, and only ``SCITEX_*API_KEY`` names are read, so the
list cannot point at another secret of the process. ``api_key_file`` instead
names a file inside ``SCITEX_HUB_ASSISTANT_KEY_DIR`` (default
``/run/secrets``), read when a request is sent (a key mounted read-only).

``staff_only: true`` shows an entry only to staff, plus the usernames in its
``users`` list (test accounts): for endpoints whose terms forbid third-party
use (TSUBAME). Every other user neither sees nor can name it. ``tools`` says the
endpoint accepts OpenAI-style tool calls; only then does the assistant get app
actions.

One invalid entry, a key this module does not know, or a list that is not JSON
closes the whole list, the default included (:func:`configuration_problem`): a
slip in one entry must never leave the same model open without its limits.

A turn goes to the entry the user chose, or to none (operator, 2026-12-22:
"Making it a fallback is not OK; switching by hand is fine"). The old
``fallback`` key is ignored and logged once; ``wait_through_gap_seconds``
(old name ``fallback_after_seconds``) only waits out a short gap of the same
entry (``assistant.serving``).

``clearance`` is the highest material grade the entry may receive
(``project_app.services.grades``: ``public`` < ``internal`` <
``confidential``; default ``internal``, the default destination's from
``SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE``). Give an endpoint inside the
deployment ``confidential``, and a public external API ``public`` when only
public material may leave.

``max_tools`` and ``tool_tokens`` bound the tool definitions one request
carries (their count, their estimated tokens); without them a known
``context_tokens`` gives a quarter of it, else the deployment's defaults
(``SCITEX_HUB_ASSISTANT_MAX_TOOLS`` / ``_TOOL_TOKENS``), sized for a
per-minute token limit. Which tools fill it: ``assistant.tool_budget``.

``record_turns: true`` keeps a full server-side record of every turn
(``assistant.turn_record``) and ``requires_approval: true`` closes the entry to
everyone, staff included, without a valid approval (``assistant.approval``).
Entries for the same ``api_base`` and ``model`` (the default destination
included) share both flags, so listing one twice never opens it. Anything but
``true`` / ``false`` there makes the entry invalid.

Every entry is still disclosed before a prompt is sent: the browser names the
destination it was shown (its ``id``), and a request naming an id that is not
in this list is refused, exactly as for the single destination before.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from django.conf import settings
from scitex_sdk.app import chat as sdk_chat

from apps.infra.llm_app.turn_retention import kept_days, record_notice

from .approval import is_approved, only_approved

logger = logging.getLogger(__name__)

_KEY_ENV = re.compile(r"^SCITEX_[A-Z0-9_]*API_KEY$")
_MAX_LABEL = 60
DEFAULT_KEY_ENV = "SCITEX_APP_LLM_API_KEY"
#: Tool definitions per request when neither the entry nor the settings say:
#: the most an OpenAI-compatible API accepts (Groq: 128) ...
DEFAULT_MAX_TOOLS = 128
#: ... and their estimated tokens (``chat_prompt.estimate_tokens``, a byte in
#: three: tool JSON counts about 2.7 times its provider tokens, dev
#: 2026-12-22: 128 tools, about 195 KB, were 24230 prompt tokens on Groq).
#: 6000 is about 2300 provider tokens, what is left of an 8000 tokens-per-
#: minute limit (Groq on_demand) after the system text, the history and a
#: 2048-token reply; it holds the page's own actions (about 3700) and a few
#: container tools.
DEFAULT_TOOL_TOKENS = 6000


def _positive_setting(name: str, default: int) -> int:
    try:
        value = int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


@dataclass(frozen=True)
class AssistantDestination:
    """One AI destination of the pane; holds the name of its key, not the key."""

    label: str
    destination: sdk_chat.ChatDestination
    api_key_env: str = ""
    tools: bool = False
    api_key_file: str = ""
    staff_only: bool = False
    users: tuple = ()
    #: Usernames for whom this entry is the default (listed first).
    default_for: tuple = ()
    #: Tokens of conversation history this destination is sent (0: derived
    #: from ``context_tokens``, else SCITEX_HUB_ASSISTANT_HISTORY_TOKENS).
    history_tokens: int = 0
    #: The model's context size in tokens (0: unknown).
    context_tokens: int = 0
    #: The model's context size when it is only to be SHOWN (0: not set): a
    #: provider with a small per-minute limit (Groq) must keep the small
    #: budgets that ``context_tokens`` would enlarge.
    shown_context_tokens: int = 0
    #: Seconds a down endpoint is waited for, on this same model ("switching"
    #: line), before the turn is refused (``assistant.serving``); 0 refuses at
    #: once. ``fallback_after_seconds`` is the old name of the key.
    wait_through_gap_seconds: int = 0
    #: The highest material grade this destination may receive
    #: (``project_app.services.grades``: public < internal < confidential).
    clearance: str = "internal"
    #: Characters of one tool result this destination reads (0: derived from
    #: ``context_tokens``, else SCITEX_HUB_ASSISTANT_RESULT_CHARS).
    result_chars: int = 0
    #: The most tool definitions one request carries, and their estimated
    #: tokens (0: derived, :meth:`tool_budget`).
    max_tools: int = 0
    tool_tokens: int = 0

    #: Every turn is recorded in full on the server (``turn_record``).
    record_turns: bool = False
    #: Only people with a valid approval may use it (``approval``).
    requires_approval: bool = False
    #: The running turn's ``turn_record.TurnRecorder``; ``transport`` refuses
    #: to send for a recording entry without one.
    recorder: object = field(default=None, compare=False, repr=False)
    #: Who asks in the running turn: their approval is read again before every
    #: request (``turn_rounds``, ``transport``).
    asked_by: object = field(default=None, compare=False, repr=False)
    #: The id the server gave the running turn, on a recording entry.
    turn_id: str = field(default="", compare=False, repr=False)

    @property
    def id(self) -> str:
        return self.destination.id

    @property
    def provider(self) -> str:
        return self.destination.provider

    @property
    def model(self) -> str:
        return self.destination.model

    @property
    def api_base(self) -> str:
        return self.destination.api_base

    def api_key(self) -> str:
        if self.api_key_file:
            try:
                return Path(self.api_key_file).read_text(encoding="utf-8").strip()
            except OSError:
                logger.warning("assistant destination key file is not readable")
                return ""
        return os.getenv(self.api_key_env, "") if self.api_key_env else ""

    def history_budget(self) -> int:
        """Tokens of history to send: the entry's own budget, else its context
        size less room for the system text, tools and the reply, else the
        deployment default (small enough for a per-minute token limit)."""
        if self.history_tokens > 0:
            return self.history_tokens
        if self.context_tokens > 0:
            reserve = int(
                getattr(settings, "SCITEX_HUB_ASSISTANT_CONTEXT_RESERVE_TOKENS", 32768)
            )
            return max(0, self.context_tokens - reserve)
        return int(getattr(settings, "SCITEX_HUB_ASSISTANT_HISTORY_TOKENS", 3000))

    def result_budget(self) -> int | None:
        """Characters of one tool result: the entry's own, else a share of a
        known context (a large model reads a whole series), else ``None``
        (the deployment default, small for a per-minute token limit)."""
        if self.result_chars > 0:
            return self.result_chars
        if self.context_tokens > 0:
            return max(2400, min(32000, self.context_tokens // 4))
        return None

    def tool_budget(self) -> tuple[int, int]:
        """``(max tools, tool-definition tokens)`` one request may carry.

        The entry's own ``max_tools`` / ``tool_tokens``; else, for a known
        context, a quarter of it for the definitions; else the deployment
        defaults (SCITEX_HUB_ASSISTANT_MAX_TOOLS / _TOOL_TOKENS), sized for a
        provider's per-minute token limit (dev, 2026-12-22: 228 tools were
        refused for their count, 128 for 26278 tokens over a limit of 8000).
        """
        default_count = _positive_setting(
            "SCITEX_HUB_ASSISTANT_MAX_TOOLS", DEFAULT_MAX_TOOLS
        )
        if self.tool_tokens > 0:
            tokens = self.tool_tokens
        elif self.context_tokens > 0:
            tokens = self.context_tokens // 4
        else:
            tokens = _positive_setting(
                "SCITEX_HUB_ASSISTANT_TOOL_TOKENS", DEFAULT_TOOL_TOKENS
            )
        return (self.max_tools or default_count), tokens

    def context_window(self) -> int:
        """The model's context size to show the user (0: unknown)."""
        return self.context_tokens or self.shown_context_tokens

    def visible_to(self, user) -> bool:
        """Listed for *user* and, when it needs approval, approved."""
        return self.listed_for(user) and self.approved_for(user)

    def approved_for(self, user) -> bool:
        """No approval needed, by the entry or by the account's own rule, or
        *user* holds a valid one (read each time)."""
        if not self.requires_approval and not only_approved(user):
            return True
        return is_approved(user, self.id)

    def listed_for(self, user) -> bool:
        """Unrestricted entries for everyone; staff-only ones for staff and ``users``."""
        if not self.staff_only:
            return True
        if not getattr(user, "is_authenticated", False):
            return False
        return bool(
            getattr(user, "is_staff", False)
            or getattr(user, "is_superuser", False)
            or getattr(user, "username", None) in self.users
        )

    def as_dict(self) -> dict:
        """The public wire form: what the user is shown before sending.

        ``context_tokens`` only when a size is configured: the pane never
        shows a guessed limit."""
        window = self.context_window()
        return {
            **({"context_tokens": window} if window > 0 else {}),
            **self.destination.as_dict(),
            "label": self.label,
            "tools": self.tools,
            "clearance": self.clearance,
            "record_notice": record_notice() if self.record_turns else "",
            **({"record_days": kept_days()} if self.record_turns else {}),
        }


def _label(value, provider: str, model: str) -> str:
    text = " ".join(str(value or "").split())[:_MAX_LABEL]
    return text or f"{provider} · {model}"


def configured_default() -> AssistantDestination | None:
    """The deployment's default destination (``SCITEX_APP_LLM_*``), if any."""
    try:
        destination = sdk_chat.configured_destination()
    except ValueError:
        return None
    return AssistantDestination(
        label=_label(
            getattr(settings, "SCITEX_HUB_ASSISTANT_DEFAULT_LABEL", ""),
            destination.provider,
            destination.model,
        ),
        destination=destination,
        api_key_env=DEFAULT_KEY_ENV,
        tools=bool(getattr(settings, "SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS", False)),
        clearance=_default_clearance(),
    )


def _default_clearance() -> str:
    """SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE; ``public`` (strictest) if invalid."""
    try:
        return _clearance(
            getattr(settings, "SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE", None)
        )
    except ValueError as exc:
        logger.error("default destination: %s; treating it as 'public'", exc)
        return "public"


def _clearance(value) -> str:
    """A destination's clearance: a grade name, ``internal`` when unset."""
    from apps.infra.project_app.services.grades import DEFAULT_GRADE, GRADES

    if value in (None, ""):
        return DEFAULT_GRADE
    if value not in GRADES:
        raise ValueError(f"clearance must be one of {', '.join(GRADES)}")
    return value


def _key_file(value) -> str:
    """The key file's path when it lies inside the configured key directory."""
    if not value:
        return ""
    base = Path(getattr(settings, "SCITEX_HUB_ASSISTANT_KEY_DIR", "/run/secrets"))
    path = Path(str(value))
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("api_key_file must be an absolute path")
    if base.resolve() not in path.resolve().parents:
        raise ValueError("api_key_file must lie in SCITEX_HUB_ASSISTANT_KEY_DIR")
    return str(path)


#: Every key an entry may have; the last two are old names.
_KEYS = frozenset(
    "label provider model api_base api_key_env api_key_file tools staff_only "
    "users default_for clearance record_turns requires_approval history_tokens "
    "context_tokens result_chars max_tools tool_tokens wait_through_gap_seconds "
    "fallback fallback_after_seconds".split()
)
_FLAGS = ("tools", "staff_only", "record_turns", "requires_approval")


def _entry(raw) -> AssistantDestination:
    if not isinstance(raw, dict):
        raise ValueError("entry is not an object")
    if unknown := sorted(set(raw) - _KEYS):
        raise ValueError(f"unknown key {', '.join(map(str, unknown))[:100]}")
    key_env = str(raw.get("api_key_env") or "")
    if key_env and not _KEY_ENV.match(key_env):
        raise ValueError("api_key_env must name a SCITEX_*API_KEY variable")
    key_file = _key_file(raw.get("api_key_file"))
    users = raw.get("users") or ()
    if not isinstance(users, (list, tuple)):
        raise ValueError("users must be a list of usernames")
    default_for = raw.get("default_for") or ()
    if not isinstance(default_for, (list, tuple)):
        raise ValueError("default_for must be a list of usernames")
    destination = sdk_chat.ChatDestination(
        str(raw.get("provider") or "").strip(),
        str(raw.get("model") or "").strip(),
        str(raw.get("api_base") or "").strip().rstrip("/"),
    )
    label = _label(raw.get("label"), destination.provider, destination.model)
    _warn_fallback(raw, label)
    return AssistantDestination(
        label=label,
        destination=destination,
        api_key_env=key_env,
        api_key_file=key_file,
        users=tuple(str(name) for name in users),
        default_for=tuple(str(name) for name in default_for),
        clearance=_clearance(raw.get("clearance")),
        **{key: _flag(raw, key) for key in _FLAGS},
        history_tokens=_tokens(raw, "history_tokens"),
        context_tokens=_tokens(raw, "context_tokens"),
        shown_context_tokens=_tokens(raw, "shown_context_tokens"),
        result_chars=_tokens(raw, "result_chars"),
        # The tool budget (``tool_budget``): count, then definition tokens.
        **{key: _tokens(raw, key) for key in ("max_tools", "tool_tokens")},
        wait_through_gap_seconds=_gap_seconds(raw),
    )


def _flag(raw: dict, name: str) -> bool:
    value = raw.get(name, False)
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be true or false")
    return value


#: Labels of entries already warned about their ``fallback`` key.
_WARNED_FALLBACK: set = set()


def _warn_fallback(raw: dict, label: str) -> None:
    """Log once per entry that its ``fallback`` key is ignored now.

    Operator, 2026-12-22: a turn never moves to another model by itself; the
    user switches models by hand in the pane.
    """
    if "fallback" not in raw or label in _WARNED_FALLBACK:
        return
    _WARNED_FALLBACK.add(label)
    logger.warning(
        "assistant destination %s: fallback is no longer supported; "
        "switch models by hand in the pane",
        label,
    )


def _gap_seconds(raw: dict) -> int:
    """``wait_through_gap_seconds``, else its old name ``fallback_after_seconds``."""
    if "wait_through_gap_seconds" in raw:
        return _tokens(raw, "wait_through_gap_seconds")
    return _tokens(raw, "fallback_after_seconds")


def _tokens(raw: dict, name: str) -> int:
    value = raw.get(name)
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _configured_extra() -> list:
    raw = getattr(settings, "SCITEX_HUB_ASSISTANT_DESTINATIONS", ())
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "[]")
        except ValueError:
            raise ValueError("it is not valid JSON") from None
    if not isinstance(raw, (list, tuple)):
        raise ValueError("it is not a list")
    entries = []
    for position, one in enumerate(raw, start=1):
        try:
            entries.append(_entry(one))
        except ValueError as exc:
            raise ValueError(f"entry {position}: {exc}") from None
    return entries


def configuration_problem() -> str:
    """Why no destination is offered at all, or ""; names no configured value."""
    try:
        _configured_extra()
    except ValueError as exc:
        return f"SCITEX_HUB_ASSISTANT_DESTINATIONS is refused: {exc}"
    return ""


#: Problems already logged: a request reads the list several times.
_LOGGED: set = set()


def log_configuration_problem() -> None:
    problem = configuration_problem()
    if problem and problem not in _LOGGED:
        _LOGGED.add(problem)
        logger.error("%s; no AI destination is offered", problem)


def is_restricted(destination) -> bool:
    """Whether a way past the list may not send to *destination*'s model."""
    if configuration_problem():
        return True
    base, model = destination.api_base.rstrip("/"), destination.model
    return any(
        (e.api_base.rstrip("/"), e.model) == (base, model)
        for e in configured_entries()
        if e.record_turns or e.requires_approval
    )


def _shared_flags(entries: list) -> list:
    """The entries, each with the flags of every entry for the same model."""

    def served(entry):
        return entry.api_base.rstrip("/"), entry.model

    recorded = {served(e) for e in entries if e.record_turns}
    closed = {served(e) for e in entries if e.requires_approval}
    return [
        replace(
            entry,
            record_turns=served(entry) in recorded,
            requires_approval=served(entry) in closed,
        )
        for entry in entries
    ]


def configured_entries() -> list[AssistantDestination]:
    """Every entry, the default first, whoever may use it; none while the list
    has a problem."""
    try:
        extra = _configured_extra()
    except ValueError:
        log_configuration_problem()
        return []
    default = configured_default()
    return _shared_flags([*([default] if default is not None else []), *extra])


def catalog(user=None) -> list[AssistantDestination]:
    """Every destination *user* may use, the default first; duplicates once.

    Without a user only unrestricted entries are listed.
    """
    unique = {}
    for entry in configured_entries():
        if entry.id not in unique and entry.visible_to(user):
            unique[entry.id] = entry
    listed = list(unique.values())
    # An entry named as this user's default (``default_for``) comes first.
    name = getattr(user, "username", None)
    own = [e for e in listed if name and name in e.default_for]
    return own[:1] + [e for e in listed if e not in own[:1]]


# EOF
