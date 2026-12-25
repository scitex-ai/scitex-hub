import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("project_app", "0052_project_slug_history"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="KeyFinding",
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
                ("place", models.CharField(max_length=64)),
                ("path", models.TextField()),
                ("line", models.PositiveIntegerField()),
                ("kind", models.CharField(max_length=64)),
                ("saved", models.BooleanField(default=False)),
                ("found_at", models.DateTimeField(auto_now_add=True)),
                ("told_at", models.DateTimeField(blank=True, null=True)),
                ("not_real_at", models.DateTimeField(blank=True, null=True)),
                (
                    "not_real_by",
                    models.ForeignKey(
                        blank=True,
                        db_constraint=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "project",
                    models.ForeignKey(
                        db_constraint=False,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="key_findings",
                        to="project_app.project",
                    ),
                ),
            ],
            options={
                "ordering": ["path", "line", "pk"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("project", "place"),
                        name="unique_key_finding_per_place",
                    )
                ],
            },
        ),
    ]
