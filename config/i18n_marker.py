#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Extraction-only translation marker for Django-free config modules."""


def gettext_noop(message):
    """Mark a literal for extraction. DELIBERATELY NOT Django's gettext_noop.

    THE MODULE DOCSTRING ABOVE IS A HARD CONSTRAINT, NOT A PREFERENCE: this
    file must not import Django at module scope. ``settings_shared.py`` line 91
    calls ``branding.normalize_env(...)`` while composing settings, so importing
    ``django.utils.translation`` here creates a cycle —

        config.branding
          -> django.utils.translation
          -> django.conf.settings          (resolves DJANGO_SETTINGS_MODULE)
          -> config.settings.__init__
          -> config.settings.settings_shared
          -> config.branding               (still half-executed)

    and settings_shared reaches back before ``normalize_env`` is defined. The
    measured failure is::

        AttributeError: partially initialized module 'config.branding' has no
        attribute 'normalize_env' (most likely due to a circular import)

    It takes down EVERY environment's settings import — it was caught by
    tests/config/test_logging_wiring_per_environment.py, which composes prod
    and staging in a subprocess, not by anything in the i18n tests.

    Using a local identity function costs nothing, because `makemessages` runs
    **xgettext**, which extracts by SOURCE TEXT and keyword name — it never
    imports this module or inspects the runtime object. So a function named
    ``gettext_noop`` here is collected exactly like Django's would be.

    The real translation happens at the USE SITE (config/context_processors.py),
    where a request is in flight, a language is active, and importing Django is
    safe.
    """
    return message
