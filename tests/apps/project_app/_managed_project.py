"""A project with everybody who may knock, for the tests of who manages it."""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

from django.contrib.auth.models import AnonymousUser, User
from django.db import transaction
from django.test import Client
from django.utils import timezone

from apps.infra.accounts_app.models import UserProfile
from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.project_app.models import (
    KeyFinding,
    Project,
    ProjectInvitation,
    ProjectMembership,
)
from apps.infra.project_app.models.repository.project import active_membership_q
from apps.infra.project_app.services import guest_access

#: name: (role, guest account?, days until the access ends)
MEMBERS = {
    "manager": ("admin", False, None),
    "other_manager": ("admin", False, None),
    "editor": ("collaborator", False, None),
    "commenter": ("commenter", False, None),
    "viewer": ("viewer", False, None),
    "guest_editor": ("collaborator", True, 30),
    "guest_commenter": ("commenter", True, 30),
    "guest_viewer": ("viewer", True, 30),
    # Rows no page can make any more: a guest never manages.
    "guest_admin": ("admin", True, None),
    "admin_until": ("admin", False, 30),
    "former_manager": ("admin", False, -1),
}
EVERYBODY = ("owner", *MEMBERS, "stranger", "visitor")
MANAGERS = {"owner", "manager", "other_manager"}


class World:
    """A private project; what is in it is asked anew each time."""

    def __init__(self):
        self.tag = uuid.uuid4().hex[:8]
        self.people = {}
        for name in (*EVERYBODY, "newcomer", "asked"):
            if name == "visitor":
                continue
            user = User.objects.create_user(
                f"{name}-{self.tag}", f"{name}-{self.tag}@example.org"
            )
            if MEMBERS.get(name, ("", False, None))[1]:
                UserProfile.objects.filter(user=user).update(
                    account_type=UserProfile.ACCOUNT_GUEST
                )
            # A fresh one: the signal cached the profile on the old one.
            self.people[name] = User.objects.get(pk=user.pk)
        project = Project.objects.create(
            name="p", slug="p", owner=self.people["owner"], visibility="private"
        )
        self.pk = project.pk
        self.rows = {
            name: ProjectMembership.objects.create(
                project=project,
                user=self.people[name],
                role=role,
                permission_level=ProjectMembership.LEVEL_OF_ROLE[role],
                expires_at=days and timezone.now() + timedelta(days=days),
            )
            for name, (role, _guest, days) in MEMBERS.items()
        }
        self.invitation = ProjectInvitation.objects.create(
            project=project,
            invited_user=self.people["asked"],
            invited_by=self.people["owner"],
            token=f"t-{self.tag}",
            expires_at=timezone.now() + timedelta(days=7),
        )
        self.invite, _raw = guest_access.create_invite(project, self.people["owner"])
        self.finding = KeyFinding.objects.create(
            project=project, place="x", path="a.txt", line=1, kind="GitHub token"
        )
        self.people["visitor"] = AnonymousUser()

    @property
    def project(self) -> Project | None:
        return Project.objects.filter(pk=self.pk).first()

    @property
    def base(self) -> str:
        return f"/{self.people['owner'].username}/p/"

    def client(self, name) -> Client:
        client = Client()
        if name != "visitor":
            client.force_login(self.people[name])
        return client

    def post(self, name, page, data):
        """*name* posts to a page of the project, with what the page sends."""
        return self.client(name).post(self.base + page, data)

    def call(self, name, method, data):
        """*name* calls the Web API about the project with a key of their own."""
        headers = {"HTTP_IDEMPOTENCY_KEY": uuid.uuid4().hex}
        # A guest account gets no key at all.
        if name != "visitor" and not MEMBERS.get(name, ("", False, None))[1]:
            _row, key = APIKey.create_key(self.people[name], "k", ["*"])
            headers["HTTP_AUTHORIZATION"] = f"Bearer {key}"
        return Client().generic(
            method,
            f"/api/v1/hub/projects/{self.people['owner'].username}~p",
            json.dumps(data),
            content_type="application/json",
            **headers,
        )

    def state(self):
        """Everything an act of the settings may change."""
        project = self.project
        if project is None:
            return "deleted"
        # Ended ones are swept away by anybody's next request: that is no act.
        members = project.memberships.filter(active_membership_q()).values_list(
            "user_id", "role", "permission_level"
        )
        return {
            "visibility": project.visibility,
            "description": project.description,
            "members": sorted(members),
            "asked": sorted(
                project.invitations.values_list("invited_user_id", "permission_level")
            ),
            "guests": sorted(project.guest_invites.values_list("pk", "status", "role")),
            "open_keys": project.key_findings.filter(not_real_at=None).count(),
        }

    def who_changes(self, act) -> set:
        """Everybody for whom *act* changes anything; each tries on their own."""
        found = set()
        before = self.state()
        for name in EVERYBODY:
            with transaction.atomic():
                act(self, name)
                if self.state() != before:
                    found.add(name)
                transaction.set_rollback(True)
        return found


def member_data(world, name, **more) -> dict:
    return {"member": world.rows[name].pk, **more}


__all__ = [
    "EVERYBODY",
    "MANAGERS",
    "MEMBERS",
    "World",
    "member_data",
]
