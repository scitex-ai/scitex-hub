import django.utils.timezone
from django.db import migrations, models


def _id():
    return models.BigAutoField(
        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
    )


class Migration(migrations.Migration):
    dependencies = [("llm_app", "0014_turn_texts_and_account_rule")]

    operations = [
        migrations.AddField(
            model_name="chatmessage",
            name="turn_id",
            field=models.UUIDField(blank=True, db_index=True, null=True),
        ),
        migrations.CreateModel(
            name="AssistantLimitedEmail",
            fields=[
                ("id", _id()),
                ("email_hash", models.CharField(max_length=64, unique=True)),
                (
                    "created_at",
                    models.DateTimeField(
                        db_index=True, default=django.utils.timezone.now
                    ),
                ),
            ],
            options={"default_permissions": ()},
        ),
        migrations.CreateModel(
            name="AssistantRecordAccess",
            fields=[
                ("id", _id()),
                (
                    "at",
                    models.DateTimeField(
                        db_index=True, default=django.utils.timezone.now
                    ),
                ),
                ("reader_id", models.BigIntegerField(db_index=True)),
                ("reader_name", models.CharField(max_length=150)),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("viewed", "Viewed"),
                            ("exported", "Exported"),
                            ("shown", "Shown with another record"),
                        ],
                        max_length=16,
                    ),
                ),
                ("turn_id", models.UUIDField(db_index=True)),
                ("person_id", models.BigIntegerField(db_index=True)),
            ],
            options={
                "ordering": ["-at", "-id"],
                "verbose_name_plural": "assistant record accesses",
            },
        ),
    ]
