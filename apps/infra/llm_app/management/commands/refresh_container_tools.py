"""Fill the pane's catalogue of container tools by running ``list`` locally.

The pane lists the SciTeX tools of the user's container on its own the first
time it needs them (``assistant/container_catalogue.py``). This command lists
them with THIS Python's ``scitex mcp start`` instead, which gives the same
answer where the Hub's venv has the same scitex as the image (dev, tests),
and keeps them under the current image's version.
"""

from __future__ import annotations

import subprocess
import sys

from django.core.management.base import BaseCommand, CommandError

from apps.infra.llm_app.assistant import container_catalogue as cat
from apps.infra.llm_app.assistant.container_client import list_command
from apps.infra.llm_app.assistant.container_operations import timeout_seconds


class Command(BaseCommand):
    help = (
        "List the SciTeX MCP tools with the local scitex and cache them for the pane."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--image-version",
            default="",
            help="Cache under this image version (default: the current image's).",
        )
        parser.add_argument(
            "--timeout", type=int, default=0, help="Seconds (default: the setting)."
        )

    def handle(self, *args, **options):
        timeout = options["timeout"] or timeout_seconds()
        command = [sys.executable, *list_command(timeout)[1:]]
        try:
            done = subprocess.run(
                command, capture_output=True, text=True, timeout=timeout, check=False
            )
        except subprocess.TimeoutExpired as exc:
            raise CommandError(f"list took longer than {timeout} s") from exc
        result = {
            "stdout": done.stdout,
            "stderr": done.stderr,
            "returncode": done.returncode,
        }
        try:
            tools = cat.listed_tools(result)
        except RuntimeError as exc:
            raise CommandError(str(exc)) from exc
        version = options["image_version"] or cat.image_version()
        count = cat.store_catalogue(version, tools)
        self.stdout.write(f"Cached {count} of {len(tools)} tools for image {version}.")


# EOF
