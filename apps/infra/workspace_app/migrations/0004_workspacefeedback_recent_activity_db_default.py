# -*- coding: utf-8 -*-
"""Database default for ``WorkspaceFeedback.recent_activity``.

0003 added the column NOT NULL without a database default, so code that does
not know the column (the previous release after a rollback) could no longer
save feedback. A database default ``[]`` keeps such inserts working; same
pattern as project_app.0048. Metadata-only on PostgreSQL.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("workspace_app", "0003_workspacefeedback_recent_activity")]

    operations = [
        migrations.AlterField(
            model_name="workspacefeedback",
            name="recent_activity",
            field=models.JSONField(blank=True, db_default=[], default=list),
        ),
    ]


# EOF
