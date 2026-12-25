"""Grandfathered storage allowance for accounts above a lowered quota."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("console_app", "0009_copy_spend_workloads"),
    ]

    operations = [
        migrations.AddField(
            model_name="userquota",
            name="storage_grandfathered_gb",
            field=models.IntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="userquota",
            name="storage_grace_until",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
