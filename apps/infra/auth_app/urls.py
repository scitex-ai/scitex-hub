#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2025-10-26 19:41:52 (ywatanabe)"
# File: /home/ywatanabe/proj/scitex-hub/apps/auth_app/urls.py
# ----------------------------------------
from __future__ import annotations

import os

__FILE__ = "./apps/auth_app/urls.py"
__DIR__ = os.path.dirname(__FILE__)
# ----------------------------------------

from django.urls import path

from . import api_views, views
from .account_linking import views as account_linking_views
from .account_switching import views as account_switching_views

app_name = "auth_app"

urlpatterns = [
    # Linked accounts and switching between them (header menu).
    path(
        "accounts/",
        account_switching_views.linked_accounts_page,
        name="linked_accounts",
    ),
    path(
        "accounts/link/",
        account_switching_views.link_account,
        name="link_account",
    ),
    path(
        "accounts/unlink/",
        account_switching_views.unlink_account,
        name="unlink_account",
    ),
    path(
        "accounts/switch/",
        account_switching_views.switch_account,
        name="switch_account",
    ),
    # Identity surface for the cards board — "who is this session?".
    path(
        "api/whoami/",
        account_linking_views.whoami,
        name="api_whoami",
    ),
    path("signup/", views.signup, name="signup"),
    path("signin/", views.login_view, name="signin"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("signout/", views.logout_view, name="signout"),
    path("forgot-password/", views.forgot_password, name="forgot_password"),
    path(
        "reset-password/<str:uidb64>/<str:token>/",
        views.reset_password,
        name="reset_password",
    ),
    path("verify-email/", views.verify_email, name="verify_email"),
    path("delete-account/", views.delete_account, name="delete_account"),
    # API endpoints for email verification
    path(
        "api/verify-email/",
        api_views.verify_email_api,
        name="api_verify_email",
    ),
    path("api/resend-otp/", api_views.resend_otp_api, name="api_resend_otp"),
    # API endpoints for signup validation
    path(
        "api/check-username/",
        api_views.check_username_availability,
        name="api_check_username",
    ),
    path(
        "api/check-email/",
        api_views.check_email_academic,
        name="api_check_email",
    ),
    # API endpoint for remote credential verification (orochi)
    path(
        "api/login/",
        api_views.verify_credentials_api,
        name="api_verify_credentials",
    ),
    # API endpoints for theme preferences
    path(
        "api/save-theme/",
        views.api_save_theme_preference,
        name="api_save_theme",
    ),
    path("api/get-theme/", views.api_get_theme_preference, name="api_get_theme"),
]

# EOF
