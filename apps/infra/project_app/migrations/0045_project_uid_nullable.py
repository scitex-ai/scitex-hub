# -*- coding: utf-8 -*-
"""Step 1/3: add ``Project.uid``, nullable, so existing rows can be backfilled.

API contract v1 decision 2: a project's public id is its ``owner/slug``
handle, and every response also carries an immutable ``uid`` that survives
renames. Steps 2 and 3 backfill one ``uuid4`` per row and then make it unique.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("project_app", "0044_project_store_tenant"),
    ]

    operations = [
        migrations.AddField(
            model_name="project",
            name="uid",
            field=models.UUIDField(editable=False, null=True),
        ),
    ]


# EOF
