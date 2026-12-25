# -*- coding: utf-8 -*-
"""Database default for ``FirstRunProgress.acknowledged_steps``.

0026 added the column NOT NULL without a database default (Django drops the
one it uses while adding the column). Code that does not know the column,
such as the previous release after a rollback, then failed to insert a row
for every new user. A database default ``{}`` keeps such inserts working;
same pattern as project_app.0048. Metadata-only on PostgreSQL.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("apps_app", "0026_firstrunprogress_acknowledged_steps")]

    operations = [
        migrations.AlterField(
            model_name="firstrunprogress",
            name="acknowledged_steps",
            field=models.JSONField(blank=True, db_default={}, default=dict),
        ),
    ]


# EOF
