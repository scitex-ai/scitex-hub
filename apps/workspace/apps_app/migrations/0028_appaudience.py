# -*- coding: utf-8 -*-
"""Per-app audience (AppAudience) and the "restricted" catalogue visibility.

A new table and a choices-only change: no data is touched, and the
previous release ignores both (rollback-safe).
"""

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("apps_app", "0027_firstrunprogress_acknowledged_steps_db_default"),
        ("organizations_app", "0002_add_organization_slug"),
        ("project_app", "0051_guest_access"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AppAudience",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("app_name", models.CharField(max_length=100, unique=True)),
                ("note", models.CharField(blank=True, max_length=200)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "organizations",
                    models.ManyToManyField(
                        blank=True,
                        related_name="app_audiences",
                        to="organizations_app.organization",
                    ),
                ),
                (
                    "projects",
                    models.ManyToManyField(
                        blank=True,
                        help_text=(
                            "Owners and collaborators of these projects may "
                            "see the app."
                        ),
                        related_name="app_audiences",
                        to="project_app.project",
                    ),
                ),
                (
                    "users",
                    models.ManyToManyField(
                        blank=True,
                        related_name="app_audiences",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={"ordering": ["app_name"]},
        ),
        migrations.AlterField(
            model_name="appsmodule",
            name="visibility",
            field=models.CharField(
                choices=[
                    ("private", "Private"),
                    ("unlisted", "Unlisted"),
                    ("public", "Public"),
                    ("internal", "Internal (staff only)"),
                    ("restricted", "Restricted"),
                ],
                default="private",
                max_length=10,
            ),
        ),
    ]


# EOF
