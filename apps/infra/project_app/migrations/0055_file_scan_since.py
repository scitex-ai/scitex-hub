"""When the scan of a project's files last began anew (``FileScan.since``).

Additive, with a database default: the previous release keeps working after a
rollback. Projects scanned already count from the day of the migration.
"""

import django.db.models.functions.datetime
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("project_app", "0054_file_findings"),
    ]

    operations = [
        migrations.AddField(
            model_name="filescan",
            name="since",
            field=models.DateTimeField(
                db_default=django.db.models.functions.datetime.Now(),
                default=django.utils.timezone.now,
            ),
        ),
    ]
