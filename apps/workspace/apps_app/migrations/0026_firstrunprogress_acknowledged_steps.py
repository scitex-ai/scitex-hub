from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("apps_app", "0025_remove_stale_agents_module")]

    operations = [
        migrations.AddField(
            model_name="firstrunprogress",
            name="acknowledged_steps",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
