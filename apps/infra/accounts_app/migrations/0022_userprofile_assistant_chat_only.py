# The opt-in "chat only" switch for the Hub assistant (2026-12-21)

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts_app", "0021_userprofile_first_compile_at"),
    ]

    operations = [
        migrations.AddField(
            model_name="userprofile",
            name="assistant_chat_only",
            field=models.BooleanField(
                default=False,
                help_text="The Hub assistant answers but runs no tools or actions",
            ),
        ),
    ]
