"""When the Hub last ran something in a Workspace (services/workspace_activity)."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("console_app", "0010_userquota_storage_grace"),
    ]

    operations = [
        migrations.AddField(
            model_name="workloadsession",
            name="tool_active_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
