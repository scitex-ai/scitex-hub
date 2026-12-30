from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("llm_app", "0007_fundedchatrequest_dispatch_key_and_more")]

    operations = [
        migrations.AddField(
            model_name="chatmessage",
            name="history_scope",
            field=models.CharField(blank=True, default="", max_length=512),
        ),
    ]
