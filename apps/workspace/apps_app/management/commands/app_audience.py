#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Restrict an app to an audience, or make it public again.

    manage.py app_audience show
    manage.py app_audience grant <app> [--user U ...] [--org SLUG ...]
                                       [--project OWNER/SLUG ...] [--note TEXT]
    manage.py app_audience revoke <app> [--user U ...] [--org ...] [--project ...]
    manage.py app_audience clear <app>      # delete the record: public again

A record restricts the app to the users, organisation members and project
members it names (staff always see it). An API that no offered app ships is
named by its package (``/api/v1/<package>/``). See services.app_audience.
"""

from __future__ import annotations

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.infra.organizations_app.models import Organization
from apps.infra.project_app.models import Project
from apps.infra.workspace_app.registry import get_module

from ...models import AppAudience


def _one(queryset, label: str, value: str):
    found = queryset.first()
    if found is None:
        raise CommandError(f"No {label} {value!r}.")
    return found


def _project(key: str):
    owner, _, slug = key.strip("/").rpartition("/")
    if not owner:
        raise CommandError(f"Project must be OWNER/SLUG, got {key!r}.")
    return _one(
        Project.objects.filter(owner__username=owner, slug=slug), "project", key
    )


def _api_packages() -> set[str]:
    from scitex_sdk.app.api_serve import admitted_plugins

    return {plugin.id for _ref, plugin in admitted_plugins()}


class Command(BaseCommand):
    help = "Restrict an app to listed users, organisations or projects."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["show", "grant", "revoke", "clear"])
        parser.add_argument("app", nargs="?", default="")
        parser.add_argument("--user", action="append", default=[])
        parser.add_argument("--org", action="append", default=[])
        parser.add_argument("--project", action="append", default=[])
        parser.add_argument("--note", default=None)

    def handle(self, *args, **opts):
        action, app = opts["action"], opts["app"]
        if action == "show":
            return self._show()
        if not app:
            raise CommandError("Name the app (its registry name / manifest slug).")
        if action == "clear":
            deleted, _ = AppAudience.objects.filter(app_name=app).delete()
            self.stdout.write(f"{app}: public" if deleted else f"{app}: no record")
            return None
        users = [_one(User.objects.filter(username=u), "user", u) for u in opts["user"]]
        orgs = [
            _one(Organization.objects.filter(slug=o), "organisation", o)
            for o in opts["org"]
        ]
        projects = [_project(p) for p in opts["project"]]
        if action == "grant":
            if get_module(app) is None and app not in _api_packages():
                raise CommandError(f"No installed app or API {app!r}.")
            with transaction.atomic():
                audience, _ = AppAudience.objects.get_or_create(app_name=app)
                audience.users.add(*users)
                audience.organizations.add(*orgs)
                audience.projects.add(*projects)
                if opts["note"] is not None:
                    audience.note = opts["note"]
                    audience.save(update_fields=["note", "updated_at"])
        else:
            audience = _one(AppAudience.objects.filter(app_name=app), "record", app)
            audience.users.remove(*users)
            audience.organizations.remove(*orgs)
            audience.projects.remove(*projects)
        self._show(app)
        return None

    def _show(self, app: str = "") -> None:
        rows = AppAudience.objects.all()
        if app:
            rows = rows.filter(app_name=app)
        for row in rows:
            users = ",".join(u.username for u in row.users.all()) or "-"
            orgs = ",".join(o.slug or o.name for o in row.organizations.all()) or "-"
            projects = (
                ",".join(f"{p.owner.username}/{p.slug}" for p in row.projects.all())
                or "-"
            )
            self.stdout.write(
                f"{row.app_name}: users={users} orgs={orgs} projects={projects}"
            )


# EOF
