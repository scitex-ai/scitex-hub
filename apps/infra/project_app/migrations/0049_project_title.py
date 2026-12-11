# -*- coding: utf-8 -*-
"""``Project.title``: an optional readable label, kept out of ``name``.

``name`` is the identifier (``owner/name``, GitHub repository-name rules);
free text such as a paper title belongs here. Additive, with a database
default, so existing rows read as untitled and code that does not know the
column keeps inserting rows. Moving free text out of existing names is a
separate, reviewed step: ``manage.py fix_project_names`` (dry run by default).
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("project_app", "0048_project_preparing"),
    ]

    operations = [
        migrations.AddField(
            model_name="project",
            name="title",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                help_text="Optional readable title; the name stays the identifier",
                max_length=200,
            ),
        ),
    ]


# EOF
