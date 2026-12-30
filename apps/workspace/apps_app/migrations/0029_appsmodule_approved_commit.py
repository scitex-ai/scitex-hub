# -*- coding: utf-8 -*-
"""The commit an approval was given for, apart from ``pinned_commit``.

A database default keeps inserts of the previous release working after a
rollback (same pattern as 0027).
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("apps_app", "0028_appaudience")]

    operations = [
        migrations.AddField(
            model_name="appsmodule",
            name="approved_commit",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                help_text="SHA of the last approved commit; set by an approval only",
                max_length=40,
            ),
        ),
    ]


# EOF
