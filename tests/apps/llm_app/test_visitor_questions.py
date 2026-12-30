"""Questions of signed-out visitors: so many per address, out of the same money."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from django.contrib.auth.models import AnonymousUser, User
from django.template.loader import render_to_string
from django.test import RequestFactory
from django.utils import translation

from apps.infra.auth_app.account_linking.models import VerifiedEmail
from apps.infra.llm_app.funded_chat import visitor
from apps.infra.llm_app.funded_chat.config import load_funded_chat_config
from apps.infra.llm_app.funded_chat.provider import ProviderPreDispatchError
from apps.infra.llm_app.funded_chat.service import (
    FundedChatDenied,
    FundedChatService,
    ProviderResult,
)
from apps.infra.llm_app.models import (
    FundedChatDailyQuota,
    FundedChatDailySpend,
    FundedChatRequest,
    FundedChatVisitorQuota,
)
from apps.infra.public_app.views.visitor_question import visitor_question

HOME, OFFICE = "203.0.113.5", "198.51.100.7"
NOON = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def switched_on(settings):
    settings.SCITEX_HUB_AI_CHAT_ENDPOINTS = {"groq": "https://api.groq.com/openai/v1"}
    settings.SCITEX_FUNDED_CHAT_ENABLED = True
    settings.SCITEX_FUNDED_CHAT_PROVIDER = "groq"
    settings.SCITEX_FUNDED_CHAT_MODEL = "groq/openai/gpt-oss-120b"
    settings.SCITEX_FUNDED_CHAT_API_KEY = "test"
    settings.SCITEX_FUNDED_CHAT_GLOBAL_DAILY_CAP_USD = "1"
    settings.SCITEX_FUNDED_CHAT_PROVIDER_DAILY_CAP_USD = "1"
    settings.SCITEX_FUNDED_CHAT_MAX_REQUEST_COST_USD = "0.02"
    settings.SCITEX_VISITOR_QUESTIONS_ENABLED = True
    settings.SCITEX_VISITOR_QUESTIONS_PER_ADDRESS = 3
    settings.SCITEX_VISITOR_QUESTIONS_PER_DAY = 200


def _answers(_config, body, _key=""):
    return ProviderResult(
        text=f"answer to {len(body)} bytes",
        prompt_tokens=100,
        completion_tokens=10,
        provider_cost_usd=Decimal("0.0005"),
    )


def _fails_before_sending(_config, _body, _key=""):
    raise ProviderPreDispatchError("not sent")


def _service(address=HOME, at=NOON):
    return visitor.VisitorChatService(
        config=load_funded_chat_config(), address=address, now=lambda: at
    )


def _ask(times=1, provider=_answers, **where):
    told = []
    for _ in range(times):
        try:
            told.append(visitor.ask(_service(**where), "What is SciTeX?", provider))
        except FundedChatDenied as denied:
            told.append(denied.category)
    return told


@pytest.mark.django_db(transaction=True)
def test_the_fourth_question_of_an_address_is_refused():
    # Arrange
    times = 4
    # Act
    told = _ask(times)
    # Assert
    assert [t.split()[0] for t in told] == ["answer"] * 3 + ["quota_reached"]


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    "where", [{"address": OFFICE}, {"at": NOON + timedelta(days=1)}]
)
def test_another_address_and_another_day_have_their_own(where):
    # Arrange
    _ask(4)
    # Act
    told = _ask(1, **where)
    # Assert
    assert told[0].startswith("answer")


@pytest.mark.django_db(transaction=True)
def test_a_network_of_ipv6_counts_as_one_address():
    # Arrange
    _ask(3, address="2001:db8:1:2::1")
    # Act
    told = _ask(1, address="2001:db8:1:2:ffff::9")
    # Assert
    assert told == ["quota_reached"]


@pytest.mark.django_db(transaction=True)
def test_the_address_itself_is_not_kept():
    # Arrange
    _ask(1)
    # Act
    kept = FundedChatVisitorQuota.objects.get().address
    # Assert
    assert HOME not in kept and len(kept) == 64


@pytest.mark.django_db(transaction=True)
def test_all_visitors_together_have_a_limit(settings):
    # Arrange
    settings.SCITEX_VISITOR_QUESTIONS_PER_DAY = 2
    _ask(2)
    # Act
    told = _ask(1, address=OFFICE)
    # Assert
    assert told == ["insufficient_balance"]


@pytest.mark.django_db(transaction=True)
def test_the_cost_counts_for_the_cap_of_the_free_messages():
    # Arrange
    _ask(2)
    # Act
    spend = FundedChatDailySpend.objects.get(scope=FundedChatDailySpend.GLOBAL_SCOPE)
    # Assert
    assert (spend.subsidy_cost_usd, spend.reserved_subsidy_usd) == (
        Decimal("0.001"),
        Decimal("0"),
    )


@pytest.mark.django_db(transaction=True)
def test_a_question_that_was_never_sent_costs_nothing():
    # Arrange
    _ask(1, _fails_before_sending)
    # Act
    row, spend = (
        FundedChatRequest.objects.get(),
        FundedChatDailySpend.objects.get(scope=FundedChatDailySpend.GLOBAL_SCOPE),
    )
    # Assert
    assert (row.status, spend.reserved_subsidy_usd) == ("failed", Decimal("0"))


def _too_many(_config, _body, _key=""):
    error = RuntimeError("limit reached")
    error.status_code = 429
    raise error


@pytest.mark.django_db(transaction=True)
def test_a_refusal_for_too_many_requests_costs_no_money():
    # Arrange
    told = _ask(1, _too_many)
    # Act
    row, spend = (
        FundedChatRequest.objects.get(),
        FundedChatDailySpend.objects.get(scope=FundedChatDailySpend.GLOBAL_SCOPE),
    )
    # Assert
    assert (told, row.status, spend.reserved_subsidy_usd, spend.subsidy_cost_usd) == (
        ["rate_limit"],
        "failed",
        Decimal("0"),
        Decimal("0"),
    )


@pytest.mark.django_db(transaction=True)
def test_a_refusal_for_too_many_requests_gives_the_question_back(settings):
    # Arrange
    user = User.objects.create_user("free-refused", email="free@example.com")
    VerifiedEmail.objects.create(user=user, email=user.email)
    service = FundedChatService(config=load_funded_chat_config(), now=lambda: NOON)
    # Act
    with pytest.raises(FundedChatDenied):
        service.execute(
            user, idempotency_key="k" * 32, request_body=b"{}", provider_call=_too_many
        )
    # Assert
    assert FundedChatDailyQuota.objects.get(user=user).claimed_count == 0


@pytest.mark.django_db(transaction=True)
def test_nobody_can_sign_in_to_the_visitors_account():
    # Arrange
    _ask(1)
    # Act
    account = User.objects.get(username=visitor.ACCOUNT)
    # Assert
    assert (account.is_active, account.has_usable_password()) == (False, False)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "name", ["SCITEX_VISITOR_QUESTIONS_ENABLED", "SCITEX_FUNDED_CHAT_ENABLED"]
)
def test_switched_off_there_is_no_box(settings, name):
    # Arrange
    setattr(settings, name, False)
    request = RequestFactory().get("/demo/")
    request.user = AnonymousUser()
    # Act
    box = visitor_question(request)
    # Assert
    assert box is None


@pytest.mark.django_db
def test_who_is_signed_in_has_the_pane_instead():
    # Arrange
    request = RequestFactory().get("/demo/")
    request.user = User.objects.create_user("visitor-signed-in")
    # Act
    box = visitor_question(request)
    # Assert
    assert box is None


def _page(**ask):
    shown = {"question": "", "answer": "", "problem": "", "left": 0, "max_chars": 500}
    with translation.override("ja"):
        return render_to_string(
            "public_app/partials/visitor_question.html", {"ask": {**shown, **ask}}
        )


def test_the_box_says_how_many_are_left_before_asking():
    # Arrange
    left = 3
    # Act
    html = _page(left=left)
    # Assert
    assert "今日はあと 3 問、無料で聞けます" in html


def test_after_the_last_one_the_box_leads_to_a_free_account():
    # Arrange
    left = 0
    # Act
    html = _page(left=left, answer="yes", question="q")
    # Assert
    assert ("1 日 10 問" in html, "<textarea" in html) == (True, False)


def test_an_answer_is_text_and_never_markup():
    # Arrange
    answer = "<script>alert(1)</script>"
    # Act
    html = _page(left=1, answer=answer, question=answer)
    # Assert
    assert "<script>" not in html


@pytest.mark.django_db
def test_the_box_says_to_whom_the_question_goes():
    # Arrange
    request = RequestFactory().get("/demo/")
    request.user = AnonymousUser()
    # Act
    with translation.override("ja"):
        box = visitor_question(request)
    # Assert
    assert box["note"] == "質問は Groq (米国) に送られます。"
