"""Offline production Dockerfile structure checks, not an image-build claim."""

from pathlib import Path
import re
import unittest

DOCKERFILE = (
    Path(__file__).resolve().parents[2]
    / "deployment/docker/docker_prod/Dockerfile.prod"
)

#: Our own packages whose version a release is tested with. ``--upgrade`` lifts
#: them through the packages that need them unless the upgrade names them, too.
CHECKED_WITH_A_RELEASE = {
    "figrecipe",
    "scitex-agent-container",
    "scitex-clew",
    "scitex-live-paper",
    "scitex-scholar",
    "scitex-sdk",
    "scitex-stats",
    "scitex-writer",
}


def _exact_versions():
    """``name -> version`` of the exact pins before and in the upgrade step."""
    exact = re.compile(
        r'^ +"([a-z0-9-]+)(?:\[[^\]]*\])?==([^"]+)"', re.MULTILINE
    )
    before, after = DOCKERFILE.read_text().split("# --- Layer C1", 1)
    upgrade = after[after.index("RUN uv pip install") :].split("\n\n", 1)[0]
    return dict(exact.findall(before)), dict(exact.findall(upgrade))


class ProductionDockerfileStructureTests(unittest.TestCase):
    def test_from_lines_are_image_declarations_not_accidental_prose(self):
        # Arrange
        declarations = [
            line
            for line in DOCKERFILE.read_text().splitlines()
            if line.startswith("FROM ")
        ]
        grammar = re.compile(
            r"FROM(?:\s+--platform=\S+)?\s+\S+(?:\s+AS\s+[A-Za-z0-9_.-]+)?",
            re.IGNORECASE,
        )
        # Act
        malformed = [line for line in declarations if not grammar.fullmatch(line)]
        # Assert
        self.assertEqual(malformed, [])

    def test_named_stages_are_unique(self):
        # Arrange
        source = DOCKERFILE.read_text()
        names = re.findall(
            r"^FROM\s+.+\s+AS\s+(\S+)\s*$", source, re.MULTILINE | re.IGNORECASE
        )
        # Act
        duplicates = {
            name.lower()
            for name in names
            if sum(other.lower() == name.lower() for other in names) > 1
        }
        # Assert
        self.assertEqual(duplicates, set())

    def test_pinned_storage_tool_is_copied_once_to_runtime(self):
        # Arrange
        source = DOCKERFILE.read_text()
        instruction = (
            "COPY --from=storage-tools-builder /out/fclones /usr/local/bin/fclones"
        )
        # Act
        copies = source.count(instruction)
        # Assert
        self.assertEqual(copies, 1)

    def test_what_a_release_is_checked_against_does_not_float(self):
        # Arrange
        pinned, upgraded = _exact_versions()
        # Act
        floating = CHECKED_WITH_A_RELEASE - upgraded.keys()
        # Assert
        self.assertEqual(floating, set())

    def test_the_upgrade_keeps_the_pinned_versions(self):
        # Arrange
        pinned, upgraded = _exact_versions()
        # Act
        different = {
            name: (pinned[name], version)
            for name, version in upgraded.items()
            if name in pinned and pinned[name] != version
        }
        # Assert
        self.assertEqual(different, {})


if __name__ == "__main__":
    unittest.main()
