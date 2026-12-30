#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/config/test_admin_error_mail.py
"""The operator must be told when hub fails.

Operator request, Telegram 2026-08-10:
「サイテクスハブの ... 失敗っていうのは必ず私にメールが届くようにしてほしいんですよ」

Until 2026-08-15 the ``mail_admins`` handler was DEFINED in
``settings_logging`` and referenced by no logger at all, so hub had never sent
a single admin error email while the config read as though it did. That is the
constitution's own example of a gate that cannot fail: "the config still lists
it and everyone believes it is working."

``test_every_defined_handler_is_attached_to_a_logger`` is the gate that would
have caught it, and it is written to catch the CLASS rather than this one
instance -- any future handler added and never wired fails it too.
"""

from __future__ import annotations

import ast
import importlib.util
import logging
import time
from pathlib import Path

import pytest

SETTINGS_DIR = Path(__file__).resolve().parents[2] / "config" / "settings"


def _load(module_filename: str):
    """Load one settings module WITHOUT importing the ``config`` package.

    ``config/__init__.py`` pulls in celery_app, so a plain
    ``from config.settings... import ...`` drags the whole application import
    graph into a test that only reads a dictionary. Loading by path keeps this
    gate runnable in any environment -- including one where the app's runtime
    dependencies are absent -- which matters because a gate you cannot run is
    a gate that quietly stops running.
    """
    return _load_path(SETTINGS_DIR / module_filename)


def _load_path(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LOGGING = _load("settings_logging.py").LOGGING
SuppressRepeatedErrors = _load("_suppress_repeated_errors.py").SuppressRepeatedErrors
parse_address_list = _load("_mail_routing.py").parse_address_list
BRANDING = _load_path(SETTINGS_DIR.parent / "branding.py")

# A handler may legitimately have no logger ONLY when its purpose is to be
# referenced by name at runtime. Each entry needs a written reason; this list
# is deliberately not a wildcard, because a blanket exemption would hide every
# future instance of the defect this file exists to prevent.
HANDLERS_ALLOWED_TO_HAVE_NO_LOGGER = {
    # A no-op sink attached on demand to silence a third-party logger.
    "null",
}

# Loggers that carry operational failure. Each must reach the operator.
LOGGERS_THAT_MUST_MAIL_ADMINS = (
    "django.request",
    "django.security",
    "scitex.errors",
    "apps.infra.project_app",
    "apps.workspace.writer_app",
    "apps.workspace.scholar_app",
    "apps.workspace.console_app",
)

def _admins_default_from_source(source: str) -> ast.expr:
    """The default expression ADMINS falls back to, read without importing.

    settings_email reads the environment at import time, so evaluating it in
    a test would measure this machine's env rather than the committed default.
    The AST shows exactly what is in the file: ADMINS = parse(getenv(KEY, DEFAULT)).
    """
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "ADMINS"
            for target in node.targets
        ):
            getenv_call = node.value.args[0]
            return getenv_call.args[1]
    raise AssertionError(
        "settings_email defines no ADMINS. The mail_admins handler would be "
        "constructed with the empty default and deliver to nobody."
    )


@pytest.fixture
def admin_mail_settings():
    """A prod-like mail configuration with an in-memory outbox.

    Works whether or not the project's Django settings are already loaded:
    standalone it configures a minimal set, and under the full suite it
    overrides only what these tests depend on. DEBUG is pinned False because
    the real handler carries require_debug_false, and a test that quietly ran
    with DEBUG=True would prove nothing about production.
    """
    from django.conf import settings as django_settings

    prod_like = dict(
        DEBUG=False,
        ADMINS=[("Operator", "operator@example.com")],
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        DEFAULT_FROM_EMAIL="hub@example.com",
        SERVER_EMAIL="hub@example.com",
        # AdminEmailHandler renders a traceback report, which reads
        # SECRET_KEY to cleanse the settings dump it embeds.
        SECRET_KEY="test-only-never-a-real-secret",
    )
    if not django_settings.configured:
        import django

        # AdminEmailHandler renders through Django's traceback reporter, which
        # walks the app registry -- so a bare settings.configure() is not
        # enough, the registry has to be populated too. Empty is fine: these
        # tests exercise the mail rail, not any application.
        django_settings.configure(INSTALLED_APPS=[], **prod_like)
        django.setup()

    from django.core import mail
    from django.test import override_settings

    with override_settings(**prod_like):
        mail.outbox = []
        yield


def _handlers_referenced_by_loggers() -> set[str]:
    referenced: set[str] = set()
    for logger in LOGGING["loggers"].values():
        referenced.update(logger.get("handlers", []))
    root = LOGGING.get("root")
    if root:
        referenced.update(root.get("handlers", []))
    return referenced


def _error_record(message: str, name: str = "django.request") -> logging.LogRecord:
    return logging.LogRecord(
        name=name,
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=None,
    )


class TestHandlersAreActuallyWired:
    def test_every_defined_handler_is_attached_to_a_logger(self):
        # Arrange
        defined = set(LOGGING["handlers"])
        # Act
        orphaned = defined - _handlers_referenced_by_loggers()
        orphaned -= HANDLERS_ALLOWED_TO_HAVE_NO_LOGGER
        # Assert
        assert not orphaned, (
            "These handlers are defined in settings_logging and referenced by "
            f"no logger, so they never run: {sorted(orphaned)}. A handler that "
            "is configured but unattached reads as a working safety mechanism "
            "to anyone who greps for it while doing nothing at all. Either "
            "attach it to the loggers it is meant to serve, or delete it. If "
            "it genuinely has no logger by design, add it to "
            "HANDLERS_ALLOWED_TO_HAVE_NO_LOGGER with the reason."
        )

    @pytest.mark.parametrize("logger_name", LOGGERS_THAT_MUST_MAIL_ADMINS)
    def test_failure_carrying_loggers_reach_the_operator(self, logger_name):
        # Arrange
        logger = LOGGING["loggers"][logger_name]
        # Act
        handlers = logger.get("handlers", [])
        # Assert
        assert "error_store" in handlers, (
            f"logger {logger_name!r} carries operational failures but does not "
            "attach 'error_store', so its errors reach a rotating log file and "
            "nobody else. This is how the visitor pool sat 14/16 quarantined "
            "for four days in August 2026."
        )

    def test_the_rail_is_the_error_store_not_one_mail_per_error(self):
        """2026-12-04: one mail per error became 289 identical mails an hour."""
        # Arrange
        handler = LOGGING["handlers"]["error_store"]
        # Act
        cls = handler["class"]
        # Assert
        assert cls == "apps.infra.errors_app.handler.ErrorStoreHandler"
        assert "mail_admins" not in LOGGING["handlers"], (
            "AdminEmailHandler is back on the rail: every error mails again"
        )

    def test_the_store_records_on_every_machine(self):
        """Whether a machine MAILS has one gate (ERRORS_NOTIFY_ENABLED); storing
        must not carry a debug filter that silently drops records."""
        # Arrange
        handler = LOGGING["handlers"]["error_store"]
        # Act
        filters = handler.get("filters", [])
        # Assert
        assert "require_debug_false" not in filters
        assert "require_debug_true" not in filters

    def test_the_degraded_mail_window_is_shared_across_workers(self):
        # Arrange
        handler = LOGGING["handlers"]["error_store"]
        # Act
        alias = handler.get("cache_alias")
        # Assert
        assert alias == "default", (
            "without a cache alias the degraded-store mail window is per "
            "process: N workers send N copies"
        )

    def test_the_handler_dotted_path_resolves_to_a_real_class(self):
        """dictConfig resolves this by STRING at startup, not by import."""
        # Arrange
        dotted = LOGGING["handlers"]["error_store"]["class"]
        module_path, class_name = dotted.rsplit(".", 1)
        source = SETTINGS_DIR.parents[1] / (module_path.replace(".", "/") + ".py")
        # Act
        defines_it = source.is_file() and f"class {class_name}" in source.read_text()
        # Assert
        assert defines_it, (
            f"settings_logging names {dotted!r} as a handler, but no such class "
            f"was found at {source}. A rename that misses it fails only when "
            "the first error tries to reach the operator."
        )


class TestAdminsAreRealRecipients:
    def test_admins_defaults_to_the_ops_alert_address(self):
        # Arrange
        email_source = (SETTINGS_DIR / "settings_email.py").read_text()
        # Act
        default = ast.unparse(_admins_default_from_source(email_source))
        # Assert
        assert default == "branding.OPS_ALERT_EMAIL", (
            "ADMINS must default to the ops alert address (dev@), not a "
            "literal and not the operator's personal inbox: the operator's "
            "inbox was flooded with Django error mail (policy 2026-11-27)."
        )

    def test_the_ops_alert_address_is_not_the_operators_inbox(self):
        # Arrange
        expected = "dev@scitex.ai"
        # Act
        actual = BRANDING.OPS_ALERT_EMAIL
        # Assert
        assert actual == expected

    def test_the_default_parses_to_one_real_recipient(self):
        # Arrange
        default = BRANDING.OPS_ALERT_EMAIL
        # Act
        admins = parse_address_list(default, "SCITEX_HUB_ADMINS")
        # Assert
        assert admins == [("dev@scitex.ai", "dev@scitex.ai")]

    def test_an_override_with_names_and_several_addresses_parses(self):
        # Arrange
        value = "Ops <dev@scitex.ai>, oncall@example.org"
        # Act
        admins = parse_address_list(value, "SCITEX_HUB_ADMINS")
        # Assert
        assert admins == [
            ("Ops", "dev@scitex.ai"),
            ("oncall@example.org", "oncall@example.org"),
        ]

    @pytest.mark.parametrize("value", ["", " , ", "not-an-address", "a@b.c, oops"])
    def test_an_empty_or_malformed_override_is_refused(self, value):
        # Arrange
        parse = lambda: parse_address_list(value, "SCITEX_HUB_ADMINS")  # noqa: E731
        # Act
        # Assert
        with pytest.raises(ValueError, match="SCITEX_HUB_ADMINS"):
            parse()

    def test_admins_is_defined_in_exactly_one_settings_module(self):
        # Arrange
        modules = sorted(SETTINGS_DIR.glob("settings_*.py"))
        # Act
        definers = [
            path.name
            for path in modules
            if any(
                line.startswith("ADMINS") for line in path.read_text().splitlines()
            )
        ]
        # Assert
        assert definers == ["settings_email.py"], (
            "ADMINS must be defined only in settings_email (star-imported by "
            f"settings_shared). Found it in {definers}. Defining it per "
            "environment is how staging ended up constructing the handler "
            "with the empty default."
        )


class TestAnErrorActuallyReachesTheOperator:
    """Trigger a real ERROR and look in the outbox.

    The card that produced this file is explicit that reading the settings is
    not proof -- reading the settings is exactly what made everyone believe
    mail_admins worked for months. So these drive Django's real
    AdminEmailHandler through the real filter and assert on delivered mail.
    """

    @staticmethod
    def _handler():
        from django.utils.log import AdminEmailHandler

        handler = AdminEmailHandler()
        handler.addFilter(SuppressRepeatedErrors())
        return handler

    def test_an_error_is_delivered_to_the_admins(self, admin_mail_settings):
        # Arrange
        from django.core import mail

        handler = self._handler()
        # Act
        handler.handle(_error_record("Template clone returned falsy"))
        # Assert
        assert len(mail.outbox) == 1

    def test_the_delivered_mail_names_the_failure(self, admin_mail_settings):
        # Arrange
        from django.core import mail

        handler = self._handler()
        # Act
        handler.handle(_error_record("Template clone returned falsy"))
        # Assert
        assert "Template clone returned falsy" in mail.outbox[0].subject

    def test_the_delivered_mail_goes_to_the_configured_admin(
        self, admin_mail_settings
    ):
        # Arrange
        from django.core import mail

        handler = self._handler()
        # Act
        handler.handle(_error_record("Template clone returned falsy"))
        # Assert
        assert mail.outbox[0].to == ["operator@example.com"]

    def test_a_storm_of_one_error_does_not_flood_the_mailbox(
        self, admin_mail_settings
    ):
        # Arrange
        from django.core import mail

        handler = self._handler()
        # Act
        for _ in range(50):
            handler.handle(_error_record("Template clone returned falsy"))
        # Assert
        assert len(mail.outbox) == 1

    def test_a_second_distinct_failure_still_gets_through_a_storm(
        self, admin_mail_settings
    ):
        # Arrange
        from django.core import mail

        handler = self._handler()
        for _ in range(50):
            handler.handle(_error_record("Template clone returned falsy"))
        # Act
        handler.handle(_error_record("Gitea project creation failed"))
        # Assert
        assert len(mail.outbox) == 2


class TestSuppressRepeatedErrors:
    """The throttle itself -- pure Python, no Django needed."""

    def test_the_first_occurrence_is_delivered(self):
        # Arrange
        suppressor = SuppressRepeatedErrors()
        # Act
        delivered = suppressor.filter(_error_record("boom"))
        # Assert
        assert delivered is True

    def test_repeats_of_the_same_error_are_dropped(self):
        # Arrange
        suppressor = SuppressRepeatedErrors()
        # Act
        verdicts = [suppressor.filter(_error_record("boom")) for _ in range(5)]
        # Assert
        assert verdicts == [True, False, False, False, False]

    def test_a_different_error_is_never_suppressed(self):
        # Arrange
        suppressor = SuppressRepeatedErrors()
        suppressor.filter(_error_record("boom"))
        # Act
        delivered = suppressor.filter(_error_record("a different failure"))
        # Assert
        assert delivered is True

    def test_the_same_message_from_another_logger_is_delivered(self):
        # Arrange
        suppressor = SuppressRepeatedErrors()
        suppressor.filter(_error_record("boom", name="django.request"))
        # Act
        delivered = suppressor.filter(_error_record("boom", name="scitex.errors"))
        # Assert
        assert delivered is True

    def test_the_suppressed_count_is_reported_in_the_next_message(self):
        # Arrange
        suppressor = SuppressRepeatedErrors(window_seconds=0.05)
        suppressor.filter(_error_record("boom"))
        for _ in range(3):
            suppressor.filter(_error_record("boom"))
        time.sleep(0.06)
        # Act
        record = _error_record("boom")
        suppressor.filter(record)
        # Assert
        assert "3 identical message(s) were suppressed" in record.getMessage(), (
            "the next message must say how many repeats were dropped, or the "
            "throttle hides the scale of an incident"
        )

    def test_the_window_reopens_once_it_has_elapsed(self):
        # Arrange
        suppressor = SuppressRepeatedErrors(window_seconds=0.05)
        suppressor.filter(_error_record("boom"))
        time.sleep(0.06)
        # Act
        delivered = suppressor.filter(_error_record("boom"))
        # Assert
        assert delivered is True

    def test_a_window_that_could_suppress_nothing_is_refused(self):
        # Arrange
        window_that_suppresses_nothing = 0
        # Act
        construct = lambda: SuppressRepeatedErrors(  # noqa: E731
            window_seconds=window_that_suppresses_nothing
        )
        # Assert
        with pytest.raises(ValueError, match="window must be positive"):
            construct()


# EOF
