from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("workspace_app", "0002_workspacefeedback")]

    operations = [
        migrations.AddField(
            model_name="workspacefeedback",
            name="recent_activity",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
