"""/api/v1/hub/capabilities over real HTTP: what a page, an app, a package can do."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.test import Client, SimpleTestCase, TestCase, override_settings

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.workspace_app import (
    capabilities,
    capability_declarations,
    capability_packages,
)

API = "/api/v1/hub/capabilities"
PASSWORD = "TestPass123!"  # pragma: allowlist secret
ALWAYS = {"id", "kind", "title", "description", "level", "size_chars", "size_tokens"}


class HubCapabilitiesTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="cap-user", password=PASSWORD)

    def setUp(self):
        # A key, because the tier without one allows 30 calls a minute and
        # this suite alone would use it up for every other public test.
        self.client = Client()
        _row, raw = APIKey.create_key(self.user, "cap", scopes=["hub:docks:read"])
        self.auth = {"HTTP_AUTHORIZATION": f"Bearer {raw}"}

    def _get(self, url=API, params=None):
        return self.client.get(url, params or {}, **self.auth)

    def _data(self, **params):
        return self._get(params=params).json()["data"]

    def _rows(self, **params):
        return self._data(**params)[1:]

    def _by_id(self, **params):
        return {row["id"]: row for row in self._rows(**params)}

    def test_it_answers_without_a_credential(self):
        # Arrange
        url = API
        # Act
        response = self.client.get(url)
        # Assert
        assert response.status_code == 200

    def test_it_answers_an_api_key(self):
        # Arrange
        url = API
        # Act
        response = self._get(url)
        # Assert
        assert response.status_code == 200

    def test_every_declared_action_names_a_served_operation(self):
        # Arrange
        expected = []
        # Act
        problems = capability_declarations.declaration_problems()
        # Assert
        assert problems == expected

    def test_every_row_has_the_fields_that_are_always_given(self):
        # Arrange
        rows = self._rows(path="/apps/writer/", level=1, budget=400000)
        # Act
        wrong = [row["id"] for row in rows if not ALWAYS <= set(row)]
        # Assert
        assert wrong == []

    def test_the_first_row_is_the_summary_of_the_others(self):
        # Arrange
        data = self._data(path="/apps/writer/")
        # Act
        summary, rows = data[0], data[1:]
        # Assert
        assert (summary["kind"], summary["items"], summary["size_chars"]) == (
            "summary",
            len(rows),
            sum(row["size_chars"] for row in rows),
        )

    def test_a_writer_page_lists_the_writer_actions_first(self):
        # Arrange
        expected = [
            "writer.compile",
            "writer.read-compile",
            "writer.edit-sections",
            "writer.add-reference",
        ]
        # Act
        rows = self._rows(path="/apps/writer/")
        # Assert
        assert [row["id"] for row in rows[:4]] == expected

    def test_a_project_page_lists_the_project_actions(self):
        # Arrange
        path = "/cap-user/some-project/"
        # Act
        rows = self._by_id(path=path, scope="page")
        # Assert
        assert "my_projects.create-project" in rows

    def test_a_live_paper_page_lists_its_actions(self):
        # Arrange
        path = "/apps/live-paper/"
        # Act
        rows = self._rows(path=path, scope="page")
        # Assert
        assert [row["id"] for row in rows] == [
            "live-paper.read-paper",
            "live-paper.trace-claim",
        ]

    def test_level_0_names_the_operation_without_its_details(self):
        # Arrange
        rows = self._by_id(app="writer", scope="app")
        # Act
        row = rows["writer.compile"]
        # Assert
        assert (row["operation"], "api" in row) == ("writer.compiles.create", False)

    def test_level_1_gives_the_api_facts_read_from_the_contract(self):
        # Arrange
        operation = capabilities.operation_index()["writer.compiles.create"]
        # Act
        api = self._by_id(app="writer", scope="app", level=1)["writer.compile"]["api"]
        # Assert
        assert (api["method"], api["url"], api["mcp_tool"], api["scope"]) == (
            operation.method,
            operation.url,
            operation.mcp_name,
            operation.scope,
        )

    def test_an_action_that_writes_needs_confirmation(self):
        # Arrange
        rows = self._by_id(app="my_projects", scope="app")
        # Act
        row = rows["my_projects.create-project"]
        # Assert
        assert (row["changes_data"], row["needs_confirmation"]) == (True, True)

    def test_an_action_that_reads_needs_no_confirmation(self):
        # Arrange
        rows = self._by_id(app="my_projects", scope="app")
        # Act
        row = rows["my_projects.list-projects"]
        # Assert
        assert (row["changes_data"], "needs_confirmation" in row) == (False, False)

    def test_a_page_only_action_has_no_operation(self):
        # Arrange
        rows = self._by_id(app="writer", scope="app")
        # Act
        row = rows["writer.edit-sections"]
        # Assert
        assert ("operation" in row, "changes_data" in row) == (False, False)

    def test_the_site_scope_lists_apps_and_packages(self):
        # Arrange
        rows = self._rows(budget=400000)
        # Act
        kinds = {row["kind"] for row in rows}
        # Assert
        assert kinds == {"app", "package"}

    def test_a_package_row_at_level_0_is_the_header_sentence(self):
        # Arrange
        rows = self._by_id(scope="packages", packages="scitex-stats")
        # Act
        row = rows["package.scitex-stats"]
        # Assert
        assert (bool(row["description"]), "detail" in row) == (True, False)

    @override_settings(SCITEX_HUB_CAPABILITIES_PACKAGES=("scitex-stats",))
    def test_a_package_row_grows_with_the_level(self):
        # Arrange
        sizes = []
        # Act
        for level in (0, 1, 2):
            rows = self._by_id(
                scope="packages", packages="scitex-stats", level=level, budget=400000
            )
            sizes.append(rows["package.scitex-stats"]["size_chars"])
        # Assert
        assert sizes[0] < sizes[1] < sizes[2]

    def test_a_row_size_is_the_size_of_its_json(self):
        # Arrange
        import json

        row = self._rows(app="writer", scope="app", level=1)[0]
        body = {k: v for k, v in row.items() if k not in ("size_chars", "size_tokens")}
        # Act
        measured = len(json.dumps(body, ensure_ascii=False, separators=(",", ":")))
        # Assert
        assert row["size_chars"] == measured

    def test_the_answer_stays_within_the_budget(self):
        # Arrange
        budget = 1500
        # Act
        summary = self._data(budget=budget)[0]
        # Assert
        assert 0 < summary["size_chars"] <= budget

    def test_a_small_budget_reports_what_it_left_out(self):
        # Arrange
        budget = 1500
        # Act
        summary = self._data(budget=budget)[0]
        # Assert
        assert len(summary["left_out"]) > 0

    @override_settings(SCITEX_HUB_CAPABILITIES_PACKAGES=("scitex-stats",))
    def test_a_row_too_large_for_the_budget_is_given_at_level_0(self):
        # Arrange
        params = {"scope": "packages", "packages": "scitex-stats", "level": 2}
        # Act
        data = self._data(budget=2000, **params)
        # Assert
        assert (data[0]["given_at_level_0"], data[1]["level"]) == (
            ["package.scitex-stats"],
            0,
        )

    def test_a_private_skill_is_never_listed(self):
        # Arrange
        rows = self._rows(scope="packages", budget=400000)
        # Act
        private = [row["id"] for row in rows if row["id"].endswith("-private")]
        # Assert
        assert private == []

    def test_a_search_puts_the_matching_action_first(self):
        # Arrange
        params = {"q": "compile manuscript pdf"}
        # Act
        rows = self._rows(**params)
        # Assert
        assert rows[0]["id"] == "writer.compile"

    def test_a_search_leaves_out_what_does_not_match(self):
        # Arrange
        params = {"q": "zzzqqqxxx"}
        # Act
        rows = self._rows(**params)
        # Assert
        assert rows == []

    def test_one_capability_is_read_by_its_id(self):
        # Arrange
        url = f"{API}/writer.compile"
        # Act
        row = self._get(url, {"level": 1}).json()["data"]
        # Assert
        assert (row["id"], row["api"]["operation_id"]) == (
            "writer.compile",
            "writer.compiles.create",
        )

    def test_an_unknown_capability_id_is_not_found(self):
        # Arrange
        url = f"{API}/no.such-thing"
        # Act
        response = self._get(url)
        # Assert
        assert response.status_code == 404

    def test_a_budget_above_the_maximum_is_cut_to_the_maximum(self):
        # Arrange
        budget = capabilities.MAX_BUDGET * 100
        # Act
        summary = self._data(budget=budget)[0]
        # Assert
        assert summary["budget_chars"] == capabilities.MAX_BUDGET

    def test_one_capability_is_never_larger_than_the_maximum(self):
        # Arrange
        ids = [row["id"] for row in capabilities.package_rows(0)]
        every_package = tuple(capability_packages.skills())
        # Act
        with self.settings(SCITEX_HUB_CAPABILITIES_PACKAGES=every_package):
            sizes = [capabilities.row_by_id(i, 2)["size_chars"] for i in ids]
        # Assert
        assert max(sizes) <= capabilities.MAX_BUDGET

    @override_settings(SCITEX_HUB_CAPABILITIES_PACKAGES=())
    def test_no_package_text_is_given_when_no_package_is_named(self):
        # Arrange
        params = {"scope": "packages", "level": 2, "budget": 400000}
        # Act
        rows = self._rows(**params)
        # Assert
        assert [r["id"] for r in rows if r["level"] != 0 or "detail" in r] == []

    @override_settings(SCITEX_HUB_CAPABILITIES_PACKAGES=())
    def test_every_package_is_still_listed_when_none_is_named(self):
        # Arrange
        params = {"scope": "packages", "level": 2, "budget": 400000}
        # Act
        rows = self._rows(**params)
        # Assert
        assert len(rows) > 0

    @override_settings(SCITEX_HUB_CAPABILITIES_PACKAGES=("scitex-stats",))
    def test_the_summary_says_which_packages_give_their_text(self):
        # Arrange
        params = {"scope": "packages", "level": 2}
        # Act
        summary = self._data(**params)[0]
        # Assert
        assert (summary["package_detail_for"], "package_detail" in summary) == (
            ["scitex-stats"],
            True,
        )

    def test_the_summary_counts_the_rows_withheld(self):
        # Arrange
        held = [
            name
            for name, row in capabilities._all_package_rows(0).items()
            if row is None
        ]
        # Act
        summary = self._data(scope="packages")[0]
        # Assert
        assert summary["withheld"] == len(held)

    def test_level_1_links_an_action_to_what_follows(self):
        # Arrange
        rows = self._by_id(app="writer", scope="app", level=1)
        # Act
        relations = rows["writer.compile"]["relations"]
        # Assert
        assert (relations["belongs_to"], relations["next"]) == (
            "writer",
            ["writer.read-compile", "live-paper.read-paper"],
        )

    def test_the_needs_of_an_action_are_its_required_inputs(self):
        # Arrange
        operation = capabilities.operation_index()["hub.projects.create"]
        expected = [f.name for f in operation.request_fields() if f.required]
        # Act
        rows = self._by_id(app="my_projects", scope="app", level=1)
        # Assert
        assert rows["my_projects.create-project"]["relations"]["needs"] == expected

    def test_an_unknown_app_is_not_found(self):
        # Arrange
        params = {"app": "no-such-app"}
        # Act
        response = self._get(params=params)
        # Assert
        assert response.status_code == 404

    def test_an_unknown_level_is_refused(self):
        # Arrange
        params = {"level": 7}
        # Act
        response = self._get(params=params)
        # Assert
        assert response.status_code == 400

    def test_a_value_that_is_no_path_still_lists_the_site(self):
        # Arrange
        params = {"path": "not-a-path"}
        # Act
        rows = self._rows(**params)
        # Assert
        assert rows[0]["kind"] == "app"

    def test_the_chat_context_names_the_page_actions(self):
        # Arrange
        from apps.infra.llm_app.page_context import page_context_prompt

        context = {"ctx_path": "/apps/writer/", "ctx_title": "Writer"}
        # Act
        prompt = page_context_prompt(context)
        # Assert
        assert "Compile the manuscript to PDF" in prompt

    def test_the_welcome_pane_lists_the_page_actions(self):
        # Arrange
        from django.template.loader import render_to_string
        from django.test import RequestFactory

        request = RequestFactory().get(
            "/chat/", {"embed": "1", "ctx_path": "/apps/writer/"}
        )
        # Act
        html = render_to_string(
            "global_base_partials/page_capabilities.html",
            _capability_context(request),
        )
        # Assert
        assert 'data-capability-id="writer.compile"' in html


def _capability_context(request) -> dict:
    from apps.infra.llm_app.templatetags.page_capabilities import capability_context

    return capability_context(request)


class PackageSkillReadingTest(SimpleTestCase):
    """What is read from a skill directory: its own public files only."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        self.skill = self.root / "_skills" / "some-skill"
        self.skill.mkdir(parents=True)
        (self.skill / "SKILL.md").write_text("---\ndescription: d\n---\nbody\n")
        (self.skill / "01_topic.md").write_text("public topic\n")

    def _topics(self) -> list:
        return [name for name, _text in capability_packages._read(self.skill)["topics"]]

    def test_a_topic_file_of_the_skill_is_read(self):
        # Arrange
        expected = ["01_topic.md"]
        # Act
        topics = self._topics()
        # Assert
        assert topics == expected

    def test_a_folder_marked_private_is_not_read(self):
        # Arrange
        for folder in ("private", "hosts-private"):
            (self.skill / folder).mkdir()
            (self.skill / folder / "02_note.md").write_text("private note\n")
        # Act
        topics = self._topics()
        # Assert
        assert topics == ["01_topic.md"]

    def test_a_link_to_a_file_outside_the_skill_is_not_read(self):
        # Arrange
        outside = self.root / "outside.md"
        outside.write_text("not part of the skill\n")
        (self.skill / "03_link.md").symlink_to(outside)
        # Act
        topics = self._topics()
        # Assert
        assert topics == ["01_topic.md"]

    def test_a_name_ending_in_private_is_private(self):
        # Arrange
        names = ["scitex-notes-private", "scitex_notes_private", "private", "scitex-io"]
        # Act
        marked = [capability_packages.is_private(name) for name in names]
        # Assert
        assert marked == [True, True, True, False]


class HubCapabilitiesBudgetTest(TestCase):
    def test_the_default_budget_holds_the_whole_site_at_level_0(self):
        # Arrange
        budget = capabilities.default_budget()
        # Act
        summary = capabilities.rows_for(budget=budget)[0]
        # Assert
        assert summary["left_out"] == []
