"""Guest-access fixtures for the browser tests: real rows in the served database.

The server under test is a separate process on the job's database, so the
fixtures are created the way an operator would: ``manage.py shell`` in the
same environment. Every call creates fresh, uniquely named accounts and a
project with real files on disk, and returns what the test needs as JSON.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]

_SCRIPT = r"""
import json, os
from django.contrib.auth.models import User
from apps.infra.accounts_app.models import UserProfile
from apps.infra.project_app.models import Project
from apps.infra.project_app.services import guest_access
from apps.infra.project_app.services.project_filesystem import get_project_filesystem_manager

tag, pw, mode = os.environ["GA_TAG"], os.environ["GA_PW"], os.environ["GA_MODE"]

def user(name, guest=False):
    u = User.objects.create_user(username=name, email=f"{name}@example.org", password=pw)
    if guest:
        UserProfile.objects.filter(user=u).update(account_type="guest")
    return User.objects.get(pk=u.pk)

owner = user(f"gaown{tag}")
guest = user(f"gagst{tag}", guest=True)
project = Project.objects.create(owner=owner, name=f"gashared{tag}", slug=f"gashared{tag}",
                                 description="Shared demo", visibility="private")
created, root = get_project_filesystem_manager(owner).create_project_directory(project, use_template=False)
(root / "notes").mkdir(parents=True, exist_ok=True)
(root / "notes" / "results.md").write_text("# Results\n\nAccuracy 0.93 on the held-out set.\n")
(root / "README.md").write_text("# Shared demo\n")
out = {"owner": owner.username, "guest": guest.username, "slug": project.slug, "project_id": project.pk}
invite, raw = guest_access.create_invite(project, owner, email=guest.email, role="viewer")
if mode == "accepted":
    guest_access.accept_invite(invite, guest)
    _, link = guest_access.create_invite(project, owner, email="", role="editor")
    out["link_token"] = link
else:
    out["invite_token"] = raw
print("GA_JSON=" + json.dumps(out))
"""


@dataclass
class GuestWorld:
    owner: str
    guest: str
    slug: str
    project_id: int
    password: str
    invite_token: str = ""
    link_token: str = ""

    @property
    def project_path(self) -> str:
        return f"/{self.owner}/{self.slug}/"


def make_guest_world(mode: str) -> GuestWorld:
    """``mode``: ``"pending"`` (invite not yet accepted) or ``"accepted"``."""
    password = "Ga-" + secrets.token_urlsafe(12)
    env = dict(os.environ, GA_TAG=secrets.token_hex(4), GA_PW=password, GA_MODE=mode)
    done = subprocess.run(
        [sys.executable, "manage.py", "shell", "-c", _SCRIPT],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=True,
    )
    line = next(
        (row for row in done.stdout.splitlines() if row.startswith("GA_JSON=")), None
    )
    assert line, (
        f"fixture produced no data:\n{done.stdout[-2000:]}\n{done.stderr[-2000:]}"
    )
    data = json.loads(line[len("GA_JSON=") :])
    return GuestWorld(password=password, **data)


def sign_in(page, base_url: str, username: str, password: str) -> None:
    page.goto(f"{base_url}/auth/signin/")
    page.fill("input[name=username]", username)
    page.fill("input[name=password]", password)
    with page.expect_navigation():
        page.locator("#login-form button[type=submit]").click()
