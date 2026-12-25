# -*- coding: utf-8 -*-
"""Step 2/3: give every existing ``Project`` its OWN ``uuid4`` uid.

One ``uuid.uuid4()`` per row, never a shared value. Only rows still NULL are
touched, so a re-run is safe and an assigned uid is never rewritten. The
reverse is a no-op; 0045's reverse drops the column.
"""

import uuid

from django.db import migrations

BATCH_SIZE = 500


def backfill_uids(apps, schema_editor):
    Project = apps.get_model("project_app", "Project")
    pending = []
    for project in Project.objects.filter(uid__isnull=True).only("pk").iterator():
        project.uid = uuid.uuid4()
        pending.append(project)
        if len(pending) >= BATCH_SIZE:
            Project.objects.bulk_update(pending, ["uid"])
            pending = []
    if pending:
        Project.objects.bulk_update(pending, ["uid"])


class Migration(migrations.Migration):
    dependencies = [
        ("project_app", "0045_project_uid_nullable"),
    ]

    operations = [
        migrations.RunPython(backfill_uids, migrations.RunPython.noop),
    ]


# EOF
