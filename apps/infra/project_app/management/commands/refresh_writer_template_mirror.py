"""Fetch the Hub's local project templates now (deploy step or cron).

Creating a project copies its templates from local copies instead of GitHub:
the Writer template (writer_template_mirror) and scitex-template's clone
(template_cache). The Hub also refreshes both by itself in the background.
"""

from django.core.management.base import BaseCommand, CommandError

from apps.infra.project_app.services import template_cache
from apps.infra.project_app.services import writer_template_mirror as mirror


class Command(BaseCommand):
    help = "Fetch the local template copies that new projects are created from."

    def handle(self, *args, **options):
        try:
            updated = mirror.refresh_mirror()
            template_cache.refresh_cache()
        except Exception as exc:
            raise CommandError(f"Could not refresh the template copies: {exc}") from exc
        writer = (
            f"Writer template at {mirror.mirror_path()} "
            f"({', '.join(mirror.wanted_refs())}) is up to date."
            if updated
            else "Writer template: another refresh is running."
        )
        self.stdout.write(writer)
        self.stdout.write("scitex-template cache is up to date.")
