# -*- coding: utf-8 -*-
"""``Project.preparing``: the row exists but its creation has not finished.

Additive, with a database default, so existing rows read as ready and code
that does not know the column keeps inserting rows.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("project_app", "0047_project_uid_unique"),
    ]

    operations = [
        migrations.AddField(
            model_name="project",
            name="preparing",
            field=models.BooleanField(
                db_default=False,
                default=False,
                help_text="The project is still being created",
            ),
        ),
    ]


# EOF
