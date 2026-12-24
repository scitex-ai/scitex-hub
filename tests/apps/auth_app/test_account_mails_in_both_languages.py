#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/apps/auth_app/test_account_mails_in_both_languages.py
"""The reset mail, the code mail and the sign-in notices follow the request.

Each Japanese case has an English one, so a missing catalogue entry cannot
pass silently.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core import mail
from django.test import Client
from django.utils import translation

PROJECT_ROOT = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.django_db


@pytest.fixture(scope="module", autouse=True)
def compiled_catalogs():
    script = PROJECT_ROOT / "scripts" / "i18n" / "compile_catalogs.py"
    result = subprocess.run(
        [sys.executable, str(script)], cwd=PROJECT_ROOT, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    translation.trans_real._translations.clear()
    yield


def _client(language):
    client = Client()
    client.cookies["django_language"] = language
    return client


@pytest.fixture
def alice():
    return get_user_model().objects.create_user(
        username="alice", email="alice@example.org", password="pw-x"
    )


@pytest.mark.parametrize(
    ("language", "subject", "greeting", "html_part"),
    [
        (
            "ja",
            "パスワードの再設定 - SciTeX",
            "alice さん\n",
            "<li>リンクの有効期限は 24 時間です</li>",
        ),
        (
            "en",
            "Password Reset Request - SciTeX",
            "Hello alice,\n",
            "<li>This link will expire in 24 hours</li>",
        ),
    ],
)
def test_reset_mail_is_in_the_language_of_the_page(alice, language, subject, greeting, html_part):
    # Arrange
    client = _client(language)
    # Act
    client.post("/auth/forgot-password/", {"email": "alice@example.org"})
    # Assert
    (message,) = mail.outbox
    assert (
        message.subject,
        message.body.startswith(greeting),
        html_part in message.alternatives[0][0],
        message.body.count("/auth/reset-password/"),
    ) == (subject, True, True, 1)


@pytest.mark.parametrize(
    ("language", "kind", "subject", "sentence"),
    [
        (
            "ja",
            "signup",
            "SciTeX の確認コード: 123456",
            "次の確認コードを入力して、アカウントの登録を完了してください:",
        ),
        (
            "en",
            "signup",
            "123456 is your SciTeX verification code",
            "Use this verification code to complete your account registration:",
        ),
        (
            "ja",
            "email_change",
            "SciTeX の確認コード: 123456",
            "次の確認コードを入力して、メールアドレスの変更を完了してください:",
        ),
        (
            "en",
            "email_change",
            "123456 is your SciTeX verification code",
            "Use this verification code to complete your email address change:",
        ),
    ],
)
def test_code_mail_is_in_the_active_language(language, kind, subject, sentence):
    # Arrange
    from apps.infra.project_app.services.email_service import EmailService

    # Act
    with translation.override(language):
        EmailService.send_otp_email("new@example.org", "123456", kind)
    # Assert
    (message,) = mail.outbox
    assert (
        message.subject,
        sentence in message.body,
        sentence in message.alternatives[0][0],
        "123456" in message.body,
    ) == (subject, True, True, True)


@pytest.mark.parametrize(
    ("language", "notice"),
    [
        ("ja", "ユーザー名またはパスワードが正しくありません。"),
        ("en", "Invalid username or password."),
    ],
)
def test_refused_sign_in_says_so_in_the_language_of_the_page(alice, language, notice):
    # Arrange
    client = _client(language)
    # Act
    response = client.post("/auth/signin/", {"username": "alice", "password": "no"})
    # Assert
    shown = [str(message) for message in get_messages(response.wsgi_request)]
    assert notice in shown or notice in response.content.decode()


# EOF
