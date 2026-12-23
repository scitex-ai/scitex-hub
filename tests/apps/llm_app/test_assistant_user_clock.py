"""The assistant knows the user's date; an answer in UTC names the wrong day in Japan."""

from datetime import datetime, timezone

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User

from apps.infra.llm_app.assistant.user_clock import clock_line
from apps.infra.llm_app.views.chat_managed import _chat_messages

#: 06:54 on the 24th in Tokyo, still the 23rd in UTC.
NOW = datetime(2026, 12, 23, 21, 54, tzinfo=timezone.utc)


def test_the_line_names_the_users_day_and_zone():
    # Arrange
    zone = "Asia/Tokyo"
    # Act
    line = clock_line(zone, NOW)
    # Assert
    assert "Thursday, 2026-12-24 06:54, time zone Asia/Tokyo (UTC+09:00)" in line


def test_a_zone_with_half_an_hour_is_written_out():
    # Arrange
    zone = "Asia/Kolkata"
    # Act
    line = clock_line(zone, NOW)
    # Assert
    assert "(UTC+05:30)" in line


@pytest.mark.parametrize(
    "sent", [None, "", 9, ["Asia/Tokyo"], "Mars/Base", "../../etc/passwd", "x" * 500]
)
def test_what_names_no_zone_makes_no_line(sent):
    # Arrange
    # Act
    line = clock_line(sent, NOW)
    # Assert
    assert line == ""


@pytest.mark.django_db(transaction=True)
def test_the_model_gets_the_line_right_before_the_question():
    # Arrange
    user = User.objects.create_user("clock-reader")
    data = {"prompt": "いつ作った？", "context": {}, "time_zone": "Asia/Tokyo"}
    # Act
    messages = async_to_sync(_chat_messages)(data, user, can_act=False)
    # Assert
    assert ["time zone Asia/Tokyo" in str(m["content"]) for m in messages[-2:]] == [
        True,
        False,
    ]
