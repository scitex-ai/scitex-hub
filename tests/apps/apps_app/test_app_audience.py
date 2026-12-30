#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Per-app visibility: a restricted app is shown and opened only by its audience.

An app is PUBLIC unless (a) its own manifest says ``"visibility":
"restricted"`` or (b) an admin-set ``AppAudience`` record names it. A
restricted app is shown to, and opens for, only the users, organisation
members and project members its record grants (plus staff). Everyone else
gets no tile, no search hit, no sidebar or store entry, and a 404 on its
routes and on its mounted API: the same answer as an app that does not
exist, so its existence is not disclosed.

The hub knows no app by name: the app here is a neutral ``acme-survey``.
"""

from __future__ import annotations

from types import SimpleNamespace

from django.contrib.auth.models import AnonymousUser, User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.http import Http404, HttpResponse
from django.test import RequestFactory, TestCase, override_settings
from scitex_sdk.app.api_exec import ApiProblem

from apps.infra.accounts_app.services.api_caller import api_caller
from apps.infra.organizations_app.models import Organization, OrganizationMembership
from apps.infra.project_app.models import Project
from apps.infra.workspace_app.registry import (
    ModuleConfig,
    register_module,
    unregister_module,
)
from apps.infra.workspace_app.site_dock import dock_rows
from apps.workspace.apps_app.management.commands.seed_apps import (
    ensure_builtin_modules,
)
from apps.workspace.apps_app.models import AppAudience
from apps.workspace.apps_app.services.app_audience import (
    AppAudienceMiddleware,
    api_owner_map,
    can_see_app,
    hidden_app_names,
    restricted_api_owner,
)
from apps.workspace.apps_app.services.launcher_dock import save_dock_apps

APP = "acme-survey"
LABEL = "Acme Survey"
DIST = "acme-survey-app"
PASSWORD = "TestPass123!"  # pragma: allowlist secret
API_OWNERS = {"acme": (APP,)}

RF = RequestFactory()


def _module(visibility: str = "public") -> ModuleConfig:
    return ModuleConfig(
        name=APP,
        label=LABEL,
        app_name="acme_survey",
        icon_fa="fas fa-poll",
        builtin=False,
        visibility=visibility,
        pip_package=DIST,
        ai_hint="Collect questionnaire answers",
    )


class _AudienceCase(TestCase):
    visibility = "public"

    @classmethod
    def setUpTestData(cls):
        cls.outsider = User.objects.create_user("outsider", password=PASSWORD)
        cls.member = User.objects.create_user("member", password=PASSWORD)
        cls.staff = User.objects.create_user(
            "operator", password=PASSWORD, is_staff=True
        )

    def setUp(self):
        register_module(_module(self.visibility))
        self.addCleanup(unregister_module, APP)

    def _tiles(self, user) -> set[str]:
        self.client.force_login(user)
        resp = self.client.get("/apps/")
        return {t["name"] for t in resp.context["tiles"]}

    def _sidebar(self, user) -> set[str]:
        self.client.force_login(user)
        resp = self.client.get("/apps/")
        return {m.name for m in resp.context["workspace_modules"]}

    def _search(self, user) -> list[str]:
        self.client.force_login(user)
        resp = self.client.get("/api/search/", {"q": "Acme"})
        return [
            r["title"]
            for g in resp.json()["groups"]
            if g["key"] == "apps"
            for r in g["results"]
        ]

    def _store(self, user) -> set[str]:
        self.client.force_login(user)
        resp = self.client.get("/apps/store/")
        return {m["app"].module_name for m in resp.context["modules"]}

    def _store_detail(self, user) -> int:
        self.client.force_login(user)
        return self.client.get(f"/apps/store/{APP}/").status_code

    def _route(self, user, path=f"/apps/{APP}/") -> int:
        """Run the visibility middleware in front of a route that answers 200."""
        request = RF.get(path)
        request.user = user
        middleware = AppAudienceMiddleware(lambda _r: HttpResponse("app-ok"))
        try:
            return middleware(request).status_code
        except Http404:
            return 404


class PublicByDefaultTest(_AudienceCase):
    """No manifest flag and no record: unchanged, everyone sees the app."""

    def test_public_app_is_on_home(self):
        # Arrange
        user = self.outsider
        # Act
        tiles = self._tiles(user)
        # Assert
        assert APP in tiles

    def test_public_app_is_found_by_search(self):
        # Arrange
        user = self.outsider
        # Act
        titles = self._search(user)
        # Assert
        assert LABEL in titles

    def test_public_app_is_in_sidebar(self):
        # Arrange
        user = self.outsider
        # Act
        names = self._sidebar(user)
        # Assert
        assert APP in names

    def test_public_app_route_is_not_gated(self):
        # Arrange
        user = AnonymousUser()
        # Act
        status = self._route(user)
        # Assert
        assert status == 200

    def test_nothing_is_hidden(self):
        # Arrange
        user = self.outsider
        # Act
        hidden = hidden_app_names(user)
        # Assert
        assert hidden == frozenset()


class AdminRecordRestrictsTest(_AudienceCase):
    """An AppAudience row restricts the app to the users it names."""

    def setUp(self):
        super().setUp()
        AppAudience.objects.create(app_name=APP).users.add(self.member)

    def test_outsider_has_no_home_tile(self):
        # Arrange
        user = self.outsider
        # Act
        tiles = self._tiles(user)
        # Assert
        assert APP not in tiles

    def test_outsider_finds_nothing_in_search(self):
        # Arrange
        user = self.outsider
        # Act
        titles = self._search(user)
        # Assert
        assert LABEL not in titles

    def test_outsider_has_no_sidebar_entry(self):
        # Arrange
        user = self.outsider
        # Act
        names = self._sidebar(user)
        # Assert
        assert APP not in names

    def test_outsider_gets_404_on_the_app_page(self):
        # Arrange
        user = self.outsider
        # Act
        status = self._route(user)
        # Assert
        assert status == 404

    def test_outsider_gets_404_below_the_app_route(self):
        # Arrange
        path = f"/apps/{APP}/api/items/"
        # Act
        status = self._route(self.outsider, path)
        # Assert
        assert status == 404

    def test_anonymous_gets_404_not_a_login_page(self):
        # Arrange
        user = AnonymousUser()
        # Act
        status = self._route(user)
        # Assert
        assert status == 404

    def test_granted_user_has_the_home_tile(self):
        # Arrange
        user = self.member
        # Act
        tiles = self._tiles(user)
        # Assert
        assert APP in tiles

    def test_granted_user_finds_it_in_search(self):
        # Arrange
        user = self.member
        # Act
        titles = self._search(user)
        # Assert
        assert LABEL in titles

    def test_granted_user_has_the_sidebar_entry(self):
        # Arrange
        user = self.member
        # Act
        names = self._sidebar(user)
        # Assert
        assert APP in names

    def test_granted_user_opens_the_app(self):
        # Arrange
        user = self.member
        # Act
        status = self._route(user)
        # Assert
        assert status == 200

    def test_staff_open_restricted_apps(self):
        # Arrange
        user = self.staff
        # Act
        status = self._route(user)
        # Assert
        assert status == 200

    def test_other_app_routes_are_untouched(self):
        # Arrange
        path = "/apps/writer/"
        # Act
        status = self._route(self.outsider, path)
        # Assert
        assert status == 200

    def test_other_app_tiles_are_untouched(self):
        # Arrange
        user = self.outsider
        # Act
        tiles = self._tiles(user)
        # Assert
        assert "writer" in tiles

    def test_store_lists_it_only_for_the_audience(self):
        # Arrange
        users = (self.outsider, self.member)
        # Act
        listed = [APP in self._store(user) for user in users]
        # Assert
        assert listed == [False, True]

    def test_store_detail_is_404_for_outsiders(self):
        # Arrange
        users = (self.outsider, self.member)
        # Act
        statuses = [self._store_detail(user) for user in users]
        # Assert
        assert statuses == [404, 200]

    def test_dock_drops_a_restricted_app(self):
        # Arrange
        ensure_builtin_modules()
        save_dock_apps(self.outsider, [APP, "writer"])
        # Act
        _favorites, items = dock_rows("/", self.outsider)
        # Assert
        assert APP not in [item.key for item in items]


class OrganisationAndProjectGrantTest(_AudienceCase):
    def setUp(self):
        super().setUp()
        self.audience = AppAudience.objects.create(app_name=APP)

    def test_organisation_members_see_the_app(self):
        # Arrange
        org = Organization.objects.create(name="Acme Research", slug="acme-research")
        OrganizationMembership.objects.create(user=self.member, organization=org)
        self.audience.organizations.add(org)
        # Act
        seen = [can_see_app(u, APP) for u in (self.member, self.outsider)]
        # Assert
        assert seen == [True, False]

    def test_project_members_see_the_app(self):
        # Arrange
        project = Project.objects.create(
            name="acme-study", slug="acme-study", owner=self.staff
        )
        project.collaborators.add(self.member)
        self.audience.projects.add(project)
        # Act
        seen = [can_see_app(u, APP) for u in (self.member, self.outsider)]
        # Assert
        assert seen == [True, False]


class ManifestRestrictedTest(_AudienceCase):
    """``"visibility": "restricted"`` in the app's manifest fails closed."""

    visibility = "restricted"

    def test_hidden_from_everyone_without_a_record(self):
        # Arrange
        user = self.member
        # Act
        status = self._route(user)
        # Assert
        assert status == 404

    def test_staff_still_see_it(self):
        # Arrange
        user = self.staff
        # Act
        seen = can_see_app(user, APP)
        # Assert
        assert seen is True

    def test_a_record_grants_access(self):
        # Arrange
        AppAudience.objects.create(app_name=APP).users.add(self.member)
        # Act
        seen = [APP in self._tiles(u) for u in (self.member, self.outsider)]
        # Assert
        assert seen == [True, False]


@override_settings(APP_AUDIENCE_API_OWNERS_OVERRIDE=API_OWNERS)
class MountedApiTest(_AudienceCase):
    """The app's own REST API (``/api/v1/<package>/``) answers 404 too."""

    def setUp(self):
        super().setUp()
        AppAudience.objects.create(app_name=APP).users.add(self.member)

    def test_owner_is_reported_for_outsiders(self):
        # Arrange
        callers = (self.outsider, None, self.member)
        # Act
        owners = [restricted_api_owner("/api/v1/acme/items", u) for u in callers]
        # Assert
        assert owners == [APP, APP, None]

    def test_other_apis_are_untouched(self):
        # Arrange
        path = "/api/v1/other/items"
        # Act
        owner = restricted_api_owner(path, self.outsider)
        # Assert
        assert owner is None

    def test_an_api_without_an_app_is_kept_by_the_name_of_its_package(self):
        # Arrange
        AppAudience.objects.create(app_name="loose").users.add(self.member)
        # Act
        owners = [
            restricted_api_owner("/api/v1/loose/items", u)
            for u in (self.outsider, self.member)
        ]
        # Assert
        assert owners == ["loose", None]

    def test_no_record_closes_the_platform_api(self):
        # Arrange
        AppAudience.objects.create(app_name="hub")
        # Act
        owner = restricted_api_owner("/api/v1/hub/projects", self.outsider)
        # Assert
        assert owner is None

    def test_api_caller_answers_404_for_outsiders(self):
        # Arrange
        request = RF.get("/api/v1/acme/items")
        request.user = self.outsider
        # Act
        try:
            api_caller(request)
            status = 200
        except ApiProblem as problem:
            status = problem.status
        # Assert
        assert status == 404

    def test_api_caller_admits_the_audience(self):
        # Arrange
        request = RF.get("/api/v1/acme/items")
        request.user = self.member
        # Act
        caller = api_caller(request)
        # Assert
        assert caller.user == self.member


class ApiOwnerMapTest(_AudienceCase):
    def test_api_owners_come_from_distributions(self):
        # Arrange
        refs = [
            SimpleNamespace(name="acme", distribution="Acme_Survey-App"),
            SimpleNamespace(name="other", distribution="other-dist"),
        ]
        # Act
        owners = api_owner_map(refs)
        # Assert
        assert owners == {"acme": (APP,)}

    def test_the_hub_own_api_belongs_to_no_app(self):
        # Arrange: built-in apps ship in the hub's own distribution.
        refs = [SimpleNamespace(name="hub", distribution="scitex-hub")]
        # Act
        owners = api_owner_map(refs)
        # Assert
        assert owners == {}


class AppAudienceCommandTest(_AudienceCase):
    """``manage.py app_audience`` is the admin's tool for the record."""

    def test_grant_records_users_and_organisations(self):
        # Arrange
        Organization.objects.create(name="Acme Research", slug="acme-research")
        # Act
        call_command(
            "app_audience", "grant", APP, "--user", "member", "--org", "acme-research"
        )
        # Assert
        audience = AppAudience.objects.get(app_name=APP)
        assert (
            [u.username for u in audience.users.all()],
            [o.slug for o in audience.organizations.all()],
        ) == (["member"], ["acme-research"])

    def test_clear_makes_the_app_public_again(self):
        # Arrange
        call_command("app_audience", "grant", APP, "--user", "member")
        # Act
        call_command("app_audience", "clear", APP)
        # Assert
        assert not AppAudience.objects.filter(app_name=APP).exists()

    def test_grant_refuses_an_unknown_user(self):
        # Arrange
        args = ("app_audience", "grant", APP, "--user", "nobody")
        # Act
        try:
            call_command(*args)
            refused = False
        except CommandError:
            refused = True
        # Assert
        assert (refused, AppAudience.objects.exists()) == (True, False)

    def test_grant_refuses_an_unknown_app(self):
        # Arrange
        args = ("app_audience", "grant", "no-such-app", "--user", "member")
        # Act
        try:
            call_command(*args)
            refused = False
        except CommandError:
            refused = True
        # Assert
        assert (refused, AppAudience.objects.exists()) == (True, False)


# EOF
