from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts_app", "0018_userprofile_keymap_preferences"),
    ]

    operations = [
        migrations.CreateModel(
            name="AccountDeletion",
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
                ("user_id", models.IntegerField(db_index=True)),
                ("username", models.CharField(db_index=True, max_length=150)),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("self", "User request"),
                            ("admin", "Django admin"),
                            ("operator", "Operator command"),
                        ],
                        max_length=16,
                    ),
                ),
                ("requested_by_id", models.IntegerField(blank=True, null=True)),
                (
                    "requested_by_username",
                    models.CharField(blank=True, max_length=150),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("failed", "Failed (retry with purge_deleted_user)"),
                            ("completed", "Completed"),
                        ],
                        db_index=True,
                        default="pending",
                        max_length=16,
                    ),
                ),
                ("steps", models.JSONField(blank=True, default=dict)),
                ("snapshot", models.JSONField(blank=True, default=dict)),
                ("attempts", models.PositiveIntegerField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "verbose_name": "Account deletion",
                "ordering": ["-created_at"],
            },
        ),
    ]
