from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("llm_app", "0010_assistantstep_result_text"),
    ]

    operations = [
        migrations.AddField(
            model_name="chatmessage",
            name="context_usage",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
