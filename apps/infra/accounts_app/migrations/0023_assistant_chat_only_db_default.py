"""Database default for ``UserProfile.assistant_chat_only``.

0022 added the column NOT NULL without a database default, so code that
does not know it (the previous release after a rollback) could not insert
a user's profile. Same pattern as apps_app.0027. Metadata-only on PostgreSQL.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts_app", "0022_userprofile_assistant_chat_only")]

    operations = [
        migrations.AlterField(
            model_name="userprofile",
            name="assistant_chat_only",
            field=models.BooleanField(
                db_default=False,
                default=False,
                help_text="The Hub assistant answers but runs no tools or actions",
            ),
        ),
    ]


# EOF
