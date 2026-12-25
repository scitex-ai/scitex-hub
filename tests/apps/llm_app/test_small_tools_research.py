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
import re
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
from tests.apps.llm_app.test_small_tools_names_and_language import needs_japanese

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
        self.project_ref = f"{name}/{self.project.slug}"
        if table:
            (self.root / "hannou_jikan.csv").write_text(table_text(), encoding="utf-8")

    def ask(self, text: str, *, project: bool = True) -> str:
        """Send *text*; the answer the person reads. ``self.events``: the stream."""
        address = reverse("llm_app:api_current_model")
        destination = self.client.get(address).json()["destination"]
        context = {"ctx_path": "/apps/my-projects/", "page": "/apps/my-projects/"}
        if project:
            context["project_slug"] = self.project_ref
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


#: A memory of the test's own. The settings take a Redis that answers on this
#: machine, which may be a running site's: clearing it empties that site's queue.
OWN_CACHE = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "small-tools-tests",
    }
}


@contextmanager
def _fresh(tmp_path, default_destination, way, mood="calls", *, table=True):
    """A provider, and a fresh person with a fresh project who reaches it."""
    with (
        SmallModel(mood) as model,
        override_settings(
            CACHES=OWN_CACHE,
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
    # Assert
    assert _numbers_of_truth(answer) == [], answer


def _section(person) -> str:
    paper = person.root / ".scitex/writer/01_manuscript/contents/results.tex"
    return paper.read_text(encoding="utf-8") if paper.is_file() else ""


def _paragraph(person) -> str:
    """The paragraph written here, without its comment lines."""
    found = re.search(r"% >>> results:.*?% <<< results:", _section(person), re.DOTALL)
    lines = found[0].splitlines() if found else []
    return "\n".join(line for line in lines if not line.startswith("%"))


def test_every_number_of_the_paragraph_is_linked_with_its_source(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        person.ask(COMPARE)
        # Act
        person.ask(WRITE)
        text = _paragraph(person)
        linked = re.findall(r"\\vclaim\{([^}]*)\}", text)
        writer = person.root / ".scitex/writer/00_shared"
        rendered = (writer / "claims_rendered.tex").read_text(encoding="utf-8")
        printed = [c for c in linked if f"v@claim@id@{c}}}" in rendered]
        registered = json.loads((writer / "claims.json").read_text(encoding="utf-8"))
    typed = re.sub(r"\\(?:vclaim|ref)\{[^}]*\}", "", text)
    left = set(registered.get("claims", registered)) - set(linked)
    # Assert: 11 numbers, each printed from its claim, none typed, none left over.
    assert (len(linked), len(printed), re.findall(r"\d", typed), left) == (
        11,
        11,
        [],
        set(),
    )


FIRST_WISH = (
    "え、英語なの？日本語がいいんだけど。あと反応時間って変だからRT（ミリ秒）にして"
)
SECOND_WISH = "さっき渡したよ。同じ表だよ。論文の段落を日本語に直して"


@needs_japanese
def test_the_paragraph_of_a_person_who_writes_japanese_is_japanese(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        # Act
        person.ask(WRITE)
        text = _paragraph(person)
    # Assert
    assert "睡眠不足の平均は統制より" in text


@needs_japanese
def test_language_and_name_in_one_message_change_paragraph_and_figure(free_ai):
    # Arrange
    with free_ai() as (model, person):
        person.ask(COMPARE)
        person.ask("結果を英語で論文に書いて")
        english, figure = _paragraph(person), person.root / "figures/hannou_jikan.png"
        before = figure.read_bytes()
        data = (person.root / "hannou_jikan.csv").read_bytes()
        # Act
        person.ask(FIRST_WISH)
        text = _paragraph(person)
        same = (person.root / "hannou_jikan.csv").read_bytes() == data
        drawn = figure.read_bytes() != before
    # Assert
    assert (
        "Reaction time was compared" in english,
        text.startswith("RT（ミリ秒）を、統制（"),
        drawn,
        same,
        len(model.requests),
    ) == (True, True, True, True, 0), text


@needs_japanese
def test_a_rewritten_paragraph_keeps_its_claims(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        person.ask(COMPARE)
        person.ask("結果を英語で論文に書いて")
        before = sorted(re.findall(r"\\vclaim\{([^}]*)\}", _paragraph(person)))
        # Act
        person.ask(SECOND_WISH)
        after = sorted(re.findall(r"\\vclaim\{([^}]*)\}", _paragraph(person)))
    # Assert
    assert (len(before), before == after) == (11, True)


@needs_japanese
def test_a_page_without_a_project_means_the_last_one(free_ai):
    # Arrange: she stood on the page for a new project, with two projects.
    with free_ai() as (model, person):
        person.ask("結果を英語で論文に書いて")
        Project.objects.create(name="other", slug="other", owner=person.user)
        # Act
        person.ask(SECOND_WISH, project=False)
        text = _paragraph(person)
    # Assert
    assert ("により比較した" in text, len(model.requests)) == (True, 0)


@needs_japanese
def test_a_name_given_with_the_first_order_is_used_at_once(free_ai):
    # Arrange
    message = "統制は通常睡眠にして、結果を論文に書いて"
    with free_ai() as (_model, person):
        # Act
        answer = person.ask(message)
        text = _paragraph(person)
    # Assert
    assert ("通常睡眠（" in text, "統制" in text) == (True, False), answer


def test_a_later_comparison_uses_the_names(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        person.ask(COMPARE)
        person.ask("統制は通常睡眠")
        # Act
        answer = person.ask("もう一度グループを比べて")
    # Assert
    assert "通常睡眠: n = 20" in answer.replace("\\", ""), answer


def test_the_ai_is_told_that_the_table_is_there(free_ai):
    # Arrange
    with free_ai("plain") as (model, person):
        person.ask(COMPARE)
        # Act
        person.ask("ところで考察には何を書くといい？")
    # Assert
    assert "Never ask him to add the table again" in str(model.requests[-1]["messages"])


def test_an_ai_without_tools_is_not_told_of_tools(listed_ai):
    # Arrange
    with listed_ai("plain", table=False) as (model, person):
        person.project.delete()
        # Act
        person.ask("天気の話をしよう", project=False)
    # Assert
    assert (
        "tools" in model.requests[0],
        "You have no tools" in model.requests[0]["messages"][0]["content"],
    ) == (False, True)


@pytest.mark.parametrize("mood", ["busy", "toolish"])
def test_a_busy_or_confused_ai_is_asked_once_more_by_itself(listed_ai, mood):
    # Arrange
    with listed_ai(mood, table=False) as (model, person):
        person.project.delete()
        # Act
        answer = person.ask("天気の話をしよう", project=False)
    # Assert
    assert ("平均とばらつき" in answer, len(model.requests)) == (True, 2)


def test_a_busy_free_ai_is_asked_once_more_and_takes_one_message(free_messages):
    # Arrange
    with free_messages("busy", table=False) as (model, person):
        # Act
        answer = person.ask("天気の話をしよう")
        left = _left(person)
    waited = [e for e in person.events if e["type"] == "waiting"]
    # Assert
    assert ("平均とばらつき" in answer, len(waited), left) == (True, 1, 9)


def test_results_asked_for_first_are_calculated_and_written(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        # Act
        answer = person.ask(WRITE)
        written = _paragraph(person)
    # Assert
    assert (_numbers_of_truth(answer), "\\vclaim{" in written) == ([], True), answer


@pytest.fixture
def no_template(settings):
    """The deployment names a template that cannot be fetched."""
    settings.SCITEX_WRITER_TEMPLATE_URL = "file:///nowhere/template.git"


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
    assert "\\vclaim{" not in text


def test_a_removed_paragraph_is_put_back_by_one_sentence(free_ai):
    # Arrange: word for word what she sent, one message after the other.
    with free_ai() as (model, person):
        person.ask(WRITE)
        before = _paragraph(person)
        removed = person.ask("論文からその段落を消して")
        gone = _paragraph(person)
        # Act
        person.ask("やっぱり戻して")
        after = _paragraph(person)
    # Assert
    assert ("「戻して」" in removed, gone, after == before, len(model.requests)) == (
        True,
        "",
        True,
        0,
    )


def test_a_change_of_the_paragraph_is_undone_and_done_again(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        person.ask("結果を英語で論文に書いて")
        english = _paragraph(person)
        person.ask("統制は baseline にして")
        renamed = _paragraph(person)
        # Act
        person.ask("やっぱり戻して")
        undone = _paragraph(person)
        person.ask("やっぱり戻して")
        again = _paragraph(person)
    # Assert
    assert (renamed != english, undone == english, again == renamed) == (True,) * 3


def test_writing_the_same_again_is_not_reported_as_a_change(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        person.ask(WRITE)
        # Act
        answer = person.ask("結果の段落をもっと短く書いて")
    # Assert
    assert ("何も変えていません" in answer, "書きました" in answer) == (True, False)


def test_a_question_after_a_result_is_answered_and_not_calculated_again(free_ai):
    # Arrange
    question = "差は有意ですか？どの検定を使ったの？"
    with free_ai() as (model, person):
        person.ask(COMPARE)
        results = person.root / "results/hannou_jikan.json"
        before = results.stat().st_mtime_ns
        # Act
        answer = person.ask(question)
        after = results.stat().st_mtime_ns
    # Assert
    assert (
        "ウェルチ" in answer,
        "3.83" in answer,
        "やり直していません" in answer,
        before == after,
        len(model.requests),
    ) == (True, True, True, True, 0), answer


def test_the_rows_that_were_not_used_are_said_and_asked_for(free_ai):
    # Arrange
    with free_ai() as (model, person):
        table = person.root / "hannou_jikan.csv"
        text = table.read_text(encoding="utf-8")
        table.write_text(text.replace("参加者,", "番号,") + "S-41,睡眠不足,\n", "utf-8")
        first = person.ask(COMPARE).replace("\\", "")
        # Act
        answer = person.ask("S-41 は計算に入っていますか？").replace("\\", "")
    # Assert
    assert (
        "使わなかった行：S-41（値なし）" in first,
        "S-41（値なし）: 使っていません" in answer,
        len(model.requests),
    ) == (True, True, 0), (first, answer)


def test_a_question_the_server_cannot_answer_goes_to_the_ai_without_values(free_ai):
    # Arrange
    with free_ai("plain") as (model, person):
        person.ask(COMPARE)
        # Act
        person.ask("p値とは何ですか？")
        sent = json.dumps(model.requests, ensure_ascii=False)
    # Assert
    assert (len(model.requests), [w for w in CALCULATED if w in sent]) == (1, [])


def test_a_figure_as_a_pdf_file_opens_no_paper(free_ai):
    # Arrange
    with free_ai() as (_model, person):
        # Act
        person.ask("2グループを比べて、図は PNG か PDF で保存してください")
    # Assert
    assert [e["type"] for e in person.events if e["type"] == "open"] == []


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
        first = "".join(e["text"] for e in person.events if e["type"] == "hint")
        # Act
        person.ask(ORIGIN)
    second = "".join(e["text"] for e in person.events if e["type"] == "hint")
    # Assert: that the table stayed here is said under every answer from it.
    assert ["得意なのは" in text for text in (first, second)] == [True, False]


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
