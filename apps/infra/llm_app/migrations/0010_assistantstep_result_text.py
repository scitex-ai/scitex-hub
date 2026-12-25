from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("llm_app", "0009_assistantstep"),
    ]

    operations = [
        migrations.AddField(
            model_name="assistantstep",
            name="result_text",
            field=models.TextField(blank=True, default=""),
        ),
    ]
