"""Fetch the Hub's copy of the "Full" project template now (deploy step or cron).

The Hub also refreshes it by itself in the background (``template_cache``).
"""

from django.core.management.base import BaseCommand, CommandError

from apps.infra.project_app.services import template_cache


class Command(BaseCommand):
    help = "Fetch the copy of the project template that new projects are made from."

    def handle(self, *args, **options):
        try:
            template_cache.refresh_cache()
        except Exception as exc:
            raise CommandError(f"Could not refresh the template cache: {exc}") from exc
        self.stdout.write("The template cache is up to date.")
