"""Questions of signed-out visitors, counted per address and day."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("llm_app", "0012_step_and_message_db_defaults")]

    operations = [
        migrations.CreateModel(
            name="FundedChatVisitorQuota",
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
                ("day", models.DateField()),
                ("address", models.CharField(max_length=64)),
                ("claimed_count", models.PositiveSmallIntegerField(default=0)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("day", "address"), name="uniq_funded_chat_visitor_day"
                    )
                ],
            },
        ),
    ]
