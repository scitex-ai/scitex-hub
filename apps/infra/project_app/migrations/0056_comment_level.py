"""The level ``comment`` between ``read`` and ``write``.

Until now everybody who could read a project could also comment in it. From
here on ``read`` is looking only, so whoever was invited to read before keeps
commenting by becoming ``comment``. Guest accounts stay on ``read``: they could
never comment with it.

Backwards, ``comment`` becomes ``read`` again, which allowed commenting then.
"""

from django.db import migrations, models


def _guests(apps, alias):
    """Accounts the gate for guests applies to (``guest_access.is_guest``)."""
    return (
        apps.get_model("accounts_app", "UserProfile")
        .objects.using(alias)
        .filter(account_type="guest", user__is_staff=False, user__is_superuser=False)
        .values("user_id")
    )


def readers_keep_commenting(apps, schema_editor):
    alias = schema_editor.connection.alias
    guests = _guests(apps, alias)
    members = apps.get_model("project_app", "ProjectMembership").objects.using(alias)
    invitations = apps.get_model("project_app", "ProjectInvitation").objects.using(
        alias
    )
    invites = apps.get_model("project_app", "GuestInvite").objects.using(alias)

    readers = members.filter(permission_level="read").exclude(user_id__in=guests)
    # What the owner sees next to a person who came by a guest invite. Before
    # the memberships: afterwards nobody is a reader any more.
    for project_id, user_id in readers.values_list("project_id", "user_id"):
        invites.filter(
            project_id=project_id,
            accepted_by_id=user_id,
            status="accepted",
            role="viewer",
        ).update(role="commenter")
    readers.filter(role="viewer").update(role="commenter")
    readers.update(permission_level="comment")

    waiting = invitations.filter(status="pending", permission_level="read").exclude(
        invited_user_id__in=guests
    )
    waiting.filter(role="viewer").update(role="commenter")
    waiting.update(permission_level="comment")


def commenters_read_again(apps, schema_editor):
    alias = schema_editor.connection.alias
    for name in ("ProjectMembership", "ProjectInvitation"):
        rows = apps.get_model("project_app", name).objects.using(alias)
        rows.filter(role="commenter").update(role="viewer")
        rows.filter(permission_level="comment").update(permission_level="read")
    invites = apps.get_model("project_app", "GuestInvite").objects.using(alias)
    invites.filter(role="commenter").update(role="viewer")


ROLES = [
    ("owner", "Owner"),
    ("admin", "Administrator"),
    ("collaborator", "Collaborator"),
    ("commenter", "Commenter"),
    ("viewer", "Viewer"),
]
LEVELS = [
    ("read", "Read Only"),
    ("comment", "Read and comment"),
    ("write", "Read/Write"),
    ("admin", "Full Admin"),
]


class Migration(migrations.Migration):
    dependencies = [
        ("accounts_app", "0020_guest_access"),
        ("project_app", "0055_file_scan_since"),
    ]

    operations = [
        migrations.AlterField(
            model_name="projectmembership",
            name="role",
            field=models.CharField(
                choices=ROLES, default="collaborator", max_length=20
            ),
        ),
        migrations.AlterField(
            model_name="projectmembership",
            name="permission_level",
            field=models.CharField(choices=LEVELS, default="read", max_length=20),
        ),
        migrations.AlterField(
            model_name="projectinvitation",
            name="role",
            field=models.CharField(
                choices=ROLES, default="collaborator", max_length=20
            ),
        ),
        migrations.AlterField(
            model_name="projectinvitation",
            name="permission_level",
            field=models.CharField(choices=LEVELS, default="write", max_length=20),
        ),
        migrations.AlterField(
            model_name="guestinvite",
            name="role",
            field=models.CharField(
                choices=[
                    ("viewer", "Viewer"),
                    ("commenter", "Commenter"),
                    ("editor", "Editor"),
                ],
                default="viewer",
                max_length=10,
            ),
        ),
        migrations.RunPython(readers_keep_commenting, commenters_read_again),
    ]
