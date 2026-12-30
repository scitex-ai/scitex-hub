"""Database defaults for chat steps and messages.

0010 and 0011 added the columns NOT NULL without a database default, so code that
does not know them (the previous release after a rollback) could not insert
a chat step or message. Same pattern as apps_app.0027. Metadata-only on PostgreSQL.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("llm_app", "0011_chatmessage_context_usage")]

    operations = [
        migrations.AlterField(
            model_name="assistantstep",
            name="result_text",
            field=models.TextField(blank=True, db_default="", default=""),
        ),
        migrations.AlterField(
            model_name="chatmessage",
            name="context_usage",
            field=models.JSONField(blank=True, db_default={}, default=dict),
        ),
    ]


# EOF
