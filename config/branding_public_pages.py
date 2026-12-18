#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Browser-tab labels for public pages (used by config/branding.py).

Pure Python, like config/branding.py: no Django import at module scope.
"""

from config.i18n_marker import gettext_noop

# Public (signed-out) pages. Without labels every one of them -- landing,
# signup, login, verify-email, pricing -- had the same tab, "SciTeX® (dev)",
# so tabs, history and screen readers could not tell them apart (UX audit
# 2026-12-04, m3). Not about a project either, so they are listed in
# NON_PROJECT_PREFIXES below too. The template tag translates these labels.
PUBLIC_PAGE_NAMES = {
    "/auth/signup/": gettext_noop("Sign up"),
    "/auth/login/": gettext_noop("Sign in"),
    "/auth/signin/": gettext_noop("Sign in"),
    "/auth/verify-email/": gettext_noop("Verify email"),
    "/auth/forgot-password/": gettext_noop("Reset password"),
    "/auth/reset-password/": gettext_noop("Reset password"),
    "/auth/delete-account/": gettext_noop("Delete account"),
    "/pricing/": gettext_noop("Pricing"),
    "/services/": gettext_noop("Services"),
    "/about/": gettext_noop("About"),
    "/security/": gettext_noop("Security"),
    "/contact/": gettext_noop("Contact"),
    "/privacy/": gettext_noop("Privacy Policy"),
    "/terms/": gettext_noop("Terms of Use"),
    "/cookies/": gettext_noop("Cookie Policy"),
    "/demo/": gettext_noop("Demo"),
}
