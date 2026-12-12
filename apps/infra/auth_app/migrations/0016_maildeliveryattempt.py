# A durable record of account-mail sends and no-send login probes, so the
# delivery state survives the container's log files (scitex-hub#1234 follow-up).

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("auth_app", "0015_remove_device_accounts"),
    ]

    operations = [
        migrations.CreateModel(
            name="MailDeliveryAttempt",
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
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("purpose", models.CharField(db_index=True, max_length=32)),
                ("ok", models.BooleanField()),
                ("reason", models.CharField(blank=True, max_length=64)),
                (
                    "smtp_code",
                    models.PositiveSmallIntegerField(blank=True, null=True),
                ),
                ("tries", models.PositiveSmallIntegerField(default=1)),
                ("recipient_domain", models.CharField(blank=True, max_length=255)),
            ],
            options={
                "verbose_name": "Mail delivery attempt",
                "verbose_name_plural": "Mail delivery attempts",
                "ordering": ["-created_at"],
            },
        ),
    ]
