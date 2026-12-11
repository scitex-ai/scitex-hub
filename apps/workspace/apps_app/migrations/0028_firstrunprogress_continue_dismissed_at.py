# -*- coding: utf-8 -*-
"""Per-user dismissal of Home's slim "Continue with <project>" row."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("apps_app", "0027_firstrunprogress_acknowledged_steps_db_default")]

    operations = [
        migrations.AddField(
            model_name="firstrunprogress",
            name="continue_dismissed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]


# EOF
