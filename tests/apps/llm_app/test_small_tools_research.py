"""A person who knows nothing asks a small free model for a piece of research.

The words are those of a doctoral student who tried it on 2026-12-24 and did not
get through, and so is the table (2 x 20 rows). The right numbers were calculated
apart from this code: 518.9 (52.14) and 589.1 (63.29), Welch t(36.657) = 3.83,
p = .000486, d = 1.21.

Two ways lead to the free AI, and the tests of the four requests take both: the
FREE MESSAGES (what a new person has on scitex.ai: ten a day, one call each) and
an AI of the deployment's list.

Real pieces: the chat's own address, a provider with a limit of 8,000 tokens a
minute (small_model.py), the recorded run in a process of its own, a real Clew
store in the run's own PostgreSQL. The AI may receive the lowest grade only, as
on the free plan; the person's file has no mark, so it may not go to it.
"""

import json
import os
from contextlib import contextmanager
from functools import partial
from uuid import uuid4

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.infra.auth_app.models import EmailVerification
from apps.infra.llm_app.assistant.small_tools import kept_back
from apps.infra.llm_app.models import FundedChatDailyQuota
from apps.infra.project_app.models import Project
from apps.infra.project_app.services.file_changes import project_root
from tests.apps.llm_app.small_model import CLAIM, LIMIT, SmallModel
from tests.apps.llm_app.test_assistant_app_operations import _user_project
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import _stream

pytestmark = pytest.mark.django_db(transaction=True)

COMPARE = "この表を2グループで比べて、図もお願い"
WRITE = "結果を論文に書いて"
SHOW_PDF = "PDFで見せて"
ORIGIN = "この589.1ってどこから来た数字？"

CONTROL = (
    "562 568 419 487 593 483 527 474 444 556 476 597 506 475 515 506 571 479 550 590"
)
SLEEP = (
    "588 685 675 540 635 637 617 562 590 598 686 546 421 526 605 604 565 529 548 625"
)


def table_text() -> str:
    rows = [("統制", v) for v in CONTROL.split()]
    rows += [("睡眠不足", v) for v in SLEEP.split()]
    lines = [f"{i},{group},{value}" for i, (group, value) in enumerate(rows, 1)]
    return "\n".join(["参加者,群,反応時間", *lines]) + "\n"


class Person:
    """A signed-in person at the chat, with one project."""

    def __init__(self, base, *, table: bool = True):
        name = f"small-{uuid4().hex[:8]}"
        self.user, self.project, self.root = _user_project(base, name, "sleep")
        self.client = Client()
        self.client.force_login(self.user)
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "ja"
        email = f"{name}@example.com"
        User.objects.filter(pk=self.user.pk).update(email=email)
        self.user.refresh_from_db()
        EmailVerification.objects.create(user=self.user, email=email, is_verified=True)
        self.said = []
        if table:
            (self.root / "hannou_jikan.csv").write_text(table_text(), encoding="utf-8")

    def ask(self, text: str, *, project: bool = True) -> str:
        """Send *text*; the answer the person reads. ``self.events``: the stream."""
        address = reverse("llm_app:api_current_model")
        destination = self.client.get(address).json()["destination"]
        context = {"ctx_path": "/apps/my-projects/", "page": "/apps/my-projects/"}
        if project:
            context["project_slug"] = f"{self.user.username}/{self.project.slug}"
        body = {
            "prompt": text,
            "destination_id": destination["id"],
            "context": context,
            "history": self.said,
        }
        self.events = _stream(
            self.client.post(
                reverse("llm_app:api_chat_stream"),
                body,
                content_type="application/json",
            )
        )
        answer = "".join(e["text"] for e in self.events if e["type"] == "chunk")
        mine = {"destination_id": destination["id"], "clearance": "public"}
        self.said = [
            *self.said,
            {"role": "user", "text": text, **mine},
            {"role": "assistant", "text": answer, **mine},
        ]
        return answer


def _tenants(users) -> dict:
    return {
        str(person.user.pk): {
            "tenant_id": str(uuid4()),
            "dsn": os.environ["SCITEX_STORE_DSN"],
            "projects": {str(person.project.pk): f"small-{uuid4().hex}"},
        }
        for person in users
    }


LISTED = {
    "SCITEX_HUB_MANAGED_ASSISTANT_ENABLED": True,
    "SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS": True,
    "SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE": "public",
}
FREE_MESSAGES = {
    "SCITEX_HUB_MANAGED_ASSISTANT_ENABLED": False,
    "SCITEX_FUNDED_CHAT_ENABLED": True,
    "SCITEX_FUNDED_CHAT_PROVIDER": "openai",
    "SCITEX_FUNDED_CHAT_MODEL": "gpt-4o-mini",
    "SCITEX_FUNDED_CHAT_API_KEY": "not-a-real-key",
    "SCITEX_FUNDED_CHAT_GLOBAL_DAILY_CAP_USD": "5",
    "SCITEX_FUNDED_CHAT_PROVIDER_DAILY_CAP_USD": "3",
    "SCITEX_FUNDED_CHAT_MAX_REQUEST_COST_USD": "0.05",
    "SCITEX_FUNDED_CHAT_REQUESTS_PER_MINUTE": 100,
}


@contextmanager
def _fresh(tmp_path, default_destination, way, mood="calls", *, table=True):
    """A provider, and a fresh person with a fresh project who reaches it."""
    with (
        SmallModel(mood) as model,
        override_settings(
            BASE_DIR=tmp_path,
            SCITEX_HUB_ASSISTANT_SMALL_TOOLS=True,
            SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED=False,
            SCITEX_HUB_CHAT_PROJECT_API_PACKAGES=(),
            SCITEX_HUB_ASSISTANT_RATE_LIMIT_WAIT_SECONDS=1,
            SCITEX_HUB_AI_CHAT_ENDPOINTS={"openai": model.base},
            **way,
        ),
    ):
        cache.clear()  # the last project of a person with the same number
        default_destination(model.base)
        person = Person(tmp_path, table=table)
        with override_settings(SCITEX_STORE_TENANT_SECRETS=_tenants([person])):
            yield model, person


@pytest.fixture(params=[FREE_MESSAGES, LISTED], ids=["free-messages", "listed"])
def free_ai(request, tmp_path, default_destination):
    """``with free_ai(mood) as (model, person)``, on both ways to the free AI."""
    return partial(_fresh, tmp_path, default_destination, request.param)


@pytest.fixture
def listed_ai(tmp_path, default_destination):
    return partial(_fresh, tmp_path, default_destination, LISTED)


@pytest.fixture
def free_messages(tmp_path, default_destination):
    return partial(_fresh, tmp_path, default_destination, FREE_MESSAGES)


def _numbers_of_truth(answer: str) -> list[str]:
    wanted = [
        "518.9",
        "52.1",
        "589.1",
        "63.3",
        "70.2",
        "3.83",
        "36.66",
        "< .001",
        "1.21",
    ]
    return [n for n in wanted if n not in answer.replace("\\", "")]


def test_the_comparison_gives_every_number_right(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        # Act
        answer = person.ask(COMPARE)
    # Assert
    assert _numbers_of_truth(answer) == [], answer


def test_the_files_the_answer_names_are_in_the_project(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        # Act
        answer = person.ask(COMPARE)
        made = [
            p
            for p in ("figures/hannou_jikan.png", "results/hannou_jikan.json")
            if (person.root / p).is_file() and p in answer.replace("\\", "")
        ]
    # Assert
    assert len(made) == 2, answer


def test_the_figure_is_shown_in_the_chat(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        # Act
        person.ask(COMPARE)
    shown = [e["media"][0]["path"] for e in person.events if e["type"] == "tool_result"]
    # Assert
    assert shown == ["figures/hannou_jikan.png"]


def test_the_paragraph_holds_the_calculated_numbers(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        person.ask(COMPARE)
        # Act
        answer = person.ask(WRITE)
        paper = person.root / ".scitex/writer/01_manuscript/contents/results.tex"
        text = paper.read_text(encoding="utf-8") if paper.is_file() else answer
    # Assert
    assert _numbers_of_truth(text) == [], text


def test_results_asked_for_first_are_calculated_and_written(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        # Act
        person.ask(WRITE)
        paper = person.root / ".scitex/writer/01_manuscript/contents/results.tex"
        text = paper.read_text(encoding="utf-8") if paper.is_file() else ""
    # Assert
    assert _numbers_of_truth(text) == [], person.said[-1]["text"]


@pytest.fixture
def no_template(environ):
    """The paper's template cannot be fetched, as in a network outage."""
    environ.set("GIT_CONFIG_COUNT", "1")
    environ.set("GIT_CONFIG_KEY_0", "url.file:///nowhere/.insteadOf")
    environ.set("GIT_CONFIG_VALUE_0", "https://github.com/")


def test_without_the_papers_template_the_numbers_are_still_right(no_template, free_ai):
    # Arrange
    with free_ai() as (_model, person):
        # Act
        answer = person.ask(COMPARE)
    # Assert
    assert _numbers_of_truth(answer) == [], answer


def test_without_the_papers_template_the_person_reads_why(no_template, free_ai):
    # Arrange
    with free_ai() as (_model, person):
        person.ask(COMPARE)
        # Act
        answer = person.ask(WRITE)
    # Assert
    assert "計算結果は残っています" in answer


def test_the_paragraph_can_be_taken_out_again(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        person.ask(WRITE)
        # Act
        person.ask("論文からその段落を消して")
        paper = person.root / ".scitex/writer/01_manuscript/contents/results.tex"
        text = paper.read_text(encoding="utf-8")
    # Assert
    assert "589.1" not in text


def test_numbers_typed_by_the_person_are_not_written(free_ai):
    # Arrange
    typed = "論文に書いて。統制 平均518.9、睡眠不足 平均589.1、t(38)=3.99"
    with free_ai() as (_model, person):
        # Act
        person.ask(typed)
        paper = person.root / ".scitex/writer/01_manuscript/contents/results.tex"
        text = paper.read_text(encoding="utf-8")
    # Assert
    assert "3.99" not in text


def test_the_person_is_told_which_typed_numbers_do_not_agree(free_ai):
    # Arrange
    typed = "論文に書いて。統制 平均518.9、睡眠不足 平均589.1、t(38)=3.99"
    with free_ai() as (_model, person):
        # Act
        answer = person.ask(typed)
    # Assert
    assert "3.99" in answer


def test_a_number_nobody_registered_is_not_known(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        # Act
        answer = person.ask("この777.7ってどこから来た数字？")
    # Assert
    assert answer == "777.7 がどこから来たかは分かりません。"


def test_values_typed_into_the_message_are_compared(free_ai):
    # Arrange
    typed = f"統制: {CONTROL}\n睡眠不足: {SLEEP}\nこれで比べて"
    with free_ai(table=False) as (_model, person):
        # Act
        answer = person.ask(typed)
    # Assert
    assert _numbers_of_truth(answer) == [], answer


def test_without_a_table_the_person_reads_the_next_step(free_ai):
    # Arrange
    with free_ai(table=False) as (_model, person):
        # Act
        answer = person.ask(COMPARE)
    # Assert
    assert "クリップ" in answer


def _clip(person, name="hannou_jikan.csv") -> str:
    """What the pane sends after a file was added with the paper clip."""
    from config.data_roots import user_data_dir

    folder = user_data_dir(person.user.username) / "downloads"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(table_text(), encoding="utf-8")
    head = "Attached files (saved in the user's workspace):"
    return f"{COMPARE}\n\n{head}\n- {folder / name}"


def test_a_file_of_the_paper_clip_arrives_in_the_project(free_ai):
    # Arrange
    with free_ai(table=False) as (_model, person):
        # Act
        person.ask(_clip(person))
        there = (person.root / "data/hannou_jikan.csv").is_file()
    # Assert
    assert there


def test_a_file_of_the_paper_clip_is_the_one_compared(free_ai):
    # Arrange
    with free_ai(table=False) as (_model, person):
        # Act
        answer = person.ask(_clip(person))
    # Assert
    assert _numbers_of_truth(answer) == [], answer


def test_a_page_without_a_project_uses_the_only_one(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        # Act
        answer = person.ask(COMPARE, project=False)
    # Assert
    assert _numbers_of_truth(answer) == [], answer


def test_a_person_without_a_project_gets_one_with_the_file_in_it(free_ai):
    # Arrange
    with free_ai(table=False) as (_model, person):
        message = _clip(person)
        person.project.delete()
        # Act
        answer = person.ask(message, project=False)
        made = Project.objects.filter(owner=person.user, is_home=False).first()
        root = project_root(made) if made else None
        there = root is not None and (root / "data/hannou_jikan.csv").is_file()
    # Assert
    assert (there, made and made.visibility) == (True, "private"), answer


def test_what_this_ai_does_well_is_said_once(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        person.ask(COMPARE)
        first = [e for e in person.events if e["type"] == "hint"]
        # Act
        person.ask(ORIGIN)
    second = [e for e in person.events if e["type"] == "hint"]
    # Assert
    assert (len(first), len(second)) == (1, 0)


def _left(person) -> int:
    taken = FundedChatDailyQuota.objects.filter(user=person.user).first()
    return 10 - (taken.claimed_count if taken else 0)


def test_each_of_the_four_requests_takes_one_free_message(free_messages):
    # Arrange
    left = []
    with free_messages() as (_model, person):
        # Act
        for text in (COMPARE, WRITE, SHOW_PDF, ORIGIN):
            person.ask(text)
            left.append(_left(person))
    # Assert
    assert left == [9, 8, 7, 6]


def test_without_a_free_message_nothing_is_calculated(free_messages):
    # Arrange
    with free_messages() as (_model, person):
        day = FundedChatDailyQuota.objects.create
        day(user=person.user, day=timezone.now().date(), claimed_count=10)
        # Act
        person.ask(COMPARE)
        made = (person.root / "results").exists()
    # Assert
    assert ([e["category"] for e in person.events if e["type"] == "error"], made) == (
        ["quota_reached"],
        False,
    )


def test_the_page_is_told_how_many_messages_are_left(free_messages):
    # Arrange
    with free_messages("plain", table=False) as (_model, person):
        # Act
        person.ask(COMPARE)
        step = [e["remaining"] for e in person.events if e["type"] == "allowance"]
        person.ask("天気の話をしよう")
    question = [e["remaining"] for e in person.events if e["type"] == "allowance"]
    # Assert
    assert (step, question) == ([9], [8])


def test_the_ai_knows_how_many_messages_are_left(free_messages):
    # Arrange
    with free_messages("plain", table=False) as (model, person):
        # Act
        person.ask("無料でAIはどれくらい使える？あとどれくらい残ってる？")
    # Assert
    assert "10 messages a day, and 9 are left" in model.requests[0]["messages"][0]["content"]


def test_a_general_question_is_answered_by_the_ai(free_messages):
    # Arrange
    with free_messages("plain") as (model, person):
        # Act
        person.ask("天気の話をしよう")
    # Assert
    assert (len(model.requests), _left_said(person)) == (1, True)


def _left_said(person) -> bool:
    return any(e["type"] == "chunk" and e["text"] for e in person.events)


@pytest.mark.parametrize("mood", ["words", "empty", "cut", "down"])
def test_the_state_of_the_ai_does_not_matter_for_a_step(free_ai, mood):
    # Arrange
    with free_ai(mood) as (_model, person):
        # Act
        answer = person.ask(COMPARE)
    # Assert
    assert _numbers_of_truth(answer) == [], answer


#: Every value and every name of the table, and the file's own name aside.
SECRETS = sorted({*CONTROL.split(), *SLEEP.split(), "統制", "睡眠不足", "反応時間", "参加者"})
CALCULATED = ["518.9", "589.1", "52.1", "63.3", "70.2", "3.83", "36.66", "1.21"]


def test_no_request_to_the_provider_holds_anything_of_the_file(free_ai):
    # Arrange
    question = "ありがとう。ところで統計の勉強は何から始めるのがいい？"
    with free_ai("plain") as (model, person):
        # Act: each step, and after each a question that goes to the AI.
        for text in (COMPARE, WRITE, SHOW_PDF, "この777.7ってどこから来た数字？"):
            person.ask(text)
            person.ask(question)
        sent = json.dumps(model.requests, ensure_ascii=False)
        found = [w for w in [*SECRETS, *CALCULATED] if w in sent]
    # Assert
    assert (len(model.requests), found) == (4, [])


def test_the_ai_is_told_that_a_result_was_shown(free_ai):
    # Arrange
    with free_ai("plain") as (model, person):
        person.ask(COMPARE)
        # Act
        person.ask("ありがとう。ところで天気は？")
    # Assert
    assert kept_back.NOTE in [m["content"] for m in model.requests[-1]["messages"]]


def test_the_steps_tag_does_not_repeat_the_answer(free_messages):
    # Arrange
    with free_messages(table=False) as (_model, person):
        # Act
        person.ask(COMPARE)
    ended = next(e for e in person.events if e["type"] == "tool_end")
    # Assert
    assert "detail" not in ended


def test_the_person_reads_that_the_table_stayed_here(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        # Act
        person.ask(COMPARE)
    said = "".join(e["text"] for e in person.events if e["type"] == "hint")
    # Assert
    assert "この表の中身は、外の AI に送られていません" in said


def test_a_question_to_the_ai_stays_under_a_third_of_the_limit(free_ai):
    # Arrange
    with free_ai("plain") as (model, person):
        person.ask(COMPARE)
        # Act
        person.ask("ありがとう。ところで何ができる？")
    # Assert
    assert max(model.costs) < LIMIT / 3


def test_a_listed_ai_that_is_down_does_not_stop_a_step(listed_ai):
    # Arrange
    with listed_ai() as (_model, person):
        cache.clear()
        os.environ["SCITEX_APP_LLM_API_BASE"] = "http://127.0.0.1:9/v1"
        # Act
        answer = person.ask(COMPARE)
    # Assert
    assert _numbers_of_truth(answer) == [], answer


def test_a_made_up_confirmation_is_not_shown(listed_ai):
    # Arrange
    with listed_ai("words") as (_model, person):
        # Act
        answer = person.ask("平均は 589.1 で合ってる？")
    # Assert
    assert CLAIM not in answer


def test_a_tool_the_ai_calls_gives_the_whole_answer(listed_ai):
    # Arrange
    with listed_ai("calls") as (model, person):
        # Act: no clear order, so the AI decides; it calls the first tool.
        answer = person.ask("グループの差が気になる。どうだろう")
    # Assert
    assert (len(model.requests), _numbers_of_truth(answer)) == (1, []), answer


def test_no_count_of_tokens_is_shown(listed_ai):
    # Arrange
    with listed_ai() as (_model, person):
        # Act
        person.ask("ところで何ができる？")
    # Assert
    assert "context_usage" not in {e["type"] for e in person.events}


def test_several_projects_are_asked_about(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        Project.objects.create(name="other", slug="other", owner=person.user)
        # Act
        answer = person.ask(COMPARE, project=False)
    # Assert
    assert ("other" in answer, "sleep" in answer) == (True, True)


# EOF
