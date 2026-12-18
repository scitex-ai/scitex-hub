# -*- coding: utf-8 -*-
"""Step 3/3: ``Project.uid`` is required, unique and generated for new rows."""

import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("project_app", "0046_project_uid_backfill"),
    ]

    operations = [
        migrations.AlterField(
            model_name="project",
            name="uid",
            field=models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
        ),
    ]


# EOF
