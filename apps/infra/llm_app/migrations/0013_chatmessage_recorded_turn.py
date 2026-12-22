from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("llm_app", "0012_assistant_turn_records_and_approvals"),
    ]

    operations = [
        migrations.AddField(
            model_name="chatmessage",
            name="recorded_turn",
            field=models.BooleanField(db_index=True, default=False),
        ),
    ]
