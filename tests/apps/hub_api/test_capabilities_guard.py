"""The served-text guard of /api/v1/hub/capabilities: no row names our machines."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

from apps.infra.workspace_app import (
    capabilities,
    capability_guard,
    capability_packages,
)

HOME_PATH = "Saved under /home/someone/results."
PRIVATE_ADDRESS = "Connect to 192.168.1.20 first."
HOST_NAME = "Runs on compute-07 at night."


class CapabilityGuardPatternTest(SimpleTestCase):
    def test_each_kind_of_internal_detail_is_recognised(self):
        # Arrange
        texts = [
            HOME_PATH,
            PRIVATE_ADDRESS,
            "10.0.0.5",
            "172.16.4.1",
            "100.64.0.6",
            HOST_NAME,
            "nas-02",
            "scitex-laptop-01",
            "the Spartan cluster",
        ]
        # Act
        found = [capability_guard.is_internal({"description": t}) for t in texts]
        # Assert
        assert found == [True] * len(texts)

    def test_ordinary_text_is_not_taken_for_internal_detail(self):
        # Arrange
        texts = [
            "https://example.com/home/page",
            "version 3.10.1",
            "8.8.8.8",
            "172.32.0.1",
            "100.128.0.1",
            "canvas-12",
            "~/proj/results",
        ]
        # Act
        found = [capability_guard.is_internal({"description": t}) for t in texts]
        # Assert
        assert found == [False] * len(texts)

    def test_text_nested_in_a_row_is_read_too(self):
        # Arrange
        row = {"api": {"inputs": [{"description": PRIVATE_ADDRESS}]}}
        # Act
        found = capability_guard.is_internal(row)
        # Assert
        assert found is True

    def test_the_setting_replaces_the_host_name_list(self):
        # Arrange
        row = {"description": "Runs on bench-3."}
        # Act
        with self.settings(SCITEX_HUB_CAPABILITIES_DENIED_HOSTS=(r"bench-\d+",)):
            found = capability_guard.is_internal(row)
        # Assert
        assert found is True


class PlantedSkillGuardTest(SimpleTestCase):
    """A skill that names a machine is given lower, or not at all; never rewritten."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)

    def _row(self, description="Does a thing.", body="How to use it.", topic="More."):
        skill = self.root / "_skills" / "planted-skill"
        skill.mkdir(parents=True, exist_ok=True)
        (skill / "SKILL.md").write_text(
            f"---\ndescription: {description}\n---\n{body}\n"
        )
        (skill / "01_topic.md").write_text(f"{topic}\n")
        read = capability_packages._read(skill)
        return capabilities.package_row("planted-skill", read, 2)

    def test_a_clean_skill_is_given_at_the_asked_level(self):
        # Arrange
        expected = 2
        # Act
        row = self._row()
        # Assert
        assert row["level"] == expected

    def test_each_kind_in_a_topic_file_leaves_out_that_file_alone(self):
        # Arrange
        kinds = [HOME_PATH, PRIVATE_ADDRESS, HOST_NAME]
        # Act
        rows = [self._row(topic=text) for text in kinds]
        # Assert
        assert [
            (row["level"], row["topics_left_out"], "01_topic" in row["detail"])
            for row in rows
        ] == [(2, 1, False)] * 3

    def test_each_kind_in_the_index_gives_the_row_at_level_0(self):
        # Arrange
        kinds = [HOME_PATH, PRIVATE_ADDRESS, HOST_NAME]
        # Act
        levels = [self._row(body=text)["level"] for text in kinds]
        # Assert
        assert levels == [0, 0, 0]

    def test_each_kind_in_the_header_sentence_withholds_the_row(self):
        # Arrange
        kinds = [HOME_PATH, PRIVATE_ADDRESS, HOST_NAME]
        # Act
        rows = [self._row(description=text) for text in kinds]
        # Assert
        assert rows == [None, None, None]

    def test_a_row_given_lower_keeps_its_text_unchanged(self):
        # Arrange
        body = "How to use it, exactly as written."
        # Act
        row = self._row(body=body, topic=HOST_NAME)
        # Assert
        assert row["detail"].endswith(body)


class InstalledSkillsGuardTest(SimpleTestCase):
    """The regression gate: nothing served from the installed skills matches."""

    def test_no_served_row_at_any_level_names_an_internal_detail(self):
        # Arrange
        every_package = tuple(capability_packages.skills())
        # Act
        with self.settings(SCITEX_HUB_CAPABILITIES_PACKAGES=every_package):
            offenders = [
                (level, row["id"])
                for level in capabilities.LEVELS
                for row in capabilities.every_row(level)
                if capability_guard.is_internal(row)
            ]
        # Assert
        assert offenders == []

    def test_the_gate_looks_at_package_text_above_level_0(self):
        # Arrange
        every_package = tuple(capability_packages.skills())
        # Act
        with self.settings(SCITEX_HUB_CAPABILITIES_PACKAGES=every_package):
            detailed = [r for r in capabilities.package_rows(2) if r["level"] > 0]
        # Assert
        assert len(detailed) > 0
