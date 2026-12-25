import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("llm_app", "0008_chatmessage_history_scope"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AssistantStep",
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
                ("turn_id", models.UUIDField(db_index=True)),
                ("kind", models.CharField(max_length=10)),
                ("name", models.CharField(max_length=128)),
                ("app", models.CharField(blank=True, default="", max_length=64)),
                (
                    "project_ref",
                    models.CharField(blank=True, default="", max_length=300),
                ),
                (
                    "destination",
                    models.CharField(blank=True, default="", max_length=200),
                ),
                ("status", models.CharField(max_length=24)),
                ("duration_ms", models.PositiveIntegerField(default=0)),
                ("input_tokens", models.PositiveIntegerField(blank=True, null=True)),
                ("output_tokens", models.PositiveIntegerField(blank=True, null=True)),
                ("arguments", models.JSONField(blank=True, default=dict)),
                (
                    "result_url",
                    models.CharField(blank=True, default="", max_length=500),
                ),
                (
                    "confirm_token",
                    models.CharField(
                        blank=True, db_index=True, default="", max_length=64
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="assistant_steps",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["created_at", "id"],
                "indexes": [
                    models.Index(
                        fields=["user", "-created_at"],
                        name="llm_app_ass_user_id_5b6c1e_idx",
                    )
                ],
            },
        ),
    ]
