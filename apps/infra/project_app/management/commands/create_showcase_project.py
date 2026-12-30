"""Create, or bring up to date, the public example project behind ``/demo/``.

The project's files ship with the Hub (``project_app/showcase_payload``): two
small tables, the starter analysis, a comparison of two groups, their recorded
runs, the paper and its Live Paper bundle. The bundle lies at the project's root because visitors cannot
open files in hidden folders. The README in that folder says where the numbers
come from. The command only copies the files, so it runs no analysis and needs
no network, claim store or LaTeX.

``SCITEX_HUB_SHOWCASE_PROJECT`` (``owner/slug``) names the project. Its owner
is the deployment's own account: created here without a password, an address or
the right to sign in. A person's account is refused.

Usage:
    python manage.py create_showcase_project
"""

import shutil
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.infra.organizations_app.models import Organization
from apps.infra.organizations_app.service_account import service_account_for
from apps.infra.project_app.models import Project
from apps.infra.project_app.services.filesystem.paths import get_project_base_path
from apps.infra.project_app.showcase import showcase_owner_slug

PAYLOAD = Path(__file__).resolve().parents[2] / "showcase_payload"
DESCRIPTION = (
    "Example paper: numbers and one statistical test traced back to their file, "
    "run and data. Example values, not a research result."
)


def official_account(name):
    """The deployment's own account ``name``; nobody can sign in as it."""
    User = get_user_model()
    user = User.objects.filter(username=name).first()
    if user is not None:
        if user.has_usable_password() or user.email:
            raise CommandError(
                f"{name} is a person's account. Name the deployment's own account "
                "in SCITEX_HUB_SHOWCASE_PROJECT."
            )
        return user
    organization = Organization.objects.filter(slug=name).first()
    if organization is not None:
        # The organisation needs this very user name for its own account.
        return service_account_for(organization)
    # Inactive, so that no Gitea or Linux account is made for it.
    user = User(username=name, is_active=False)
    user.set_unusable_password()
    user.save()
    return user


def files_are_current(root):
    return all(
        (root / source.relative_to(PAYLOAD)).is_file()
        and (root / source.relative_to(PAYLOAD)).read_bytes() == source.read_bytes()
        for source in PAYLOAD.rglob("*")
        if source.is_file()
    )


def replace_files(root):
    """Swap the whole folder, so that a reader never meets half a project."""
    new, old = (root.with_name(f".{root.name}.{word}") for word in ("new", "old"))
    for leftover in (new, old):
        shutil.rmtree(leftover, ignore_errors=True)
    shutil.copytree(PAYLOAD, new)
    if root.exists():
        root.rename(old)
    new.rename(root)
    shutil.rmtree(old, ignore_errors=True)


class Command(BaseCommand):
    help = "Create or update the public example project that /demo/ shows"

    def handle(self, *args, **options):
        named = showcase_owner_slug()
        if named is None:
            raise CommandError("SCITEX_HUB_SHOWCASE_PROJECT names no owner/slug.")
        owner_name, slug = named
        owner = official_account(owner_name)
        fields = {
            "name": slug,
            "description": DESCRIPTION,
            "visibility": "public",
            "directory_created": True,
        }
        project = Project(owner=owner, slug=slug, **fields)
        root = get_project_base_path(project) / slug
        changed = False
        if not files_are_current(root):
            replace_files(root)
            changed = True
        rows = Project.objects.filter(owner=owner, slug=slug)
        if not rows.exists():
            # bulk_create sends no signals: they would make a Gitea repository
            # and put the empty Writer template over these files.
            Project.objects.bulk_create([project])
            changed = True
        elif not rows.filter(**fields).exists():
            rows.update(**fields)
            changed = True
        state = "is ready" if changed else "was already up to date"
        self.stdout.write(f"/{owner_name}/{slug}/ {state}. See /demo/.")


# EOF
