"""What a provider read from its prompt cache, per model round.

NULL where the provider does not say, so code that does not know the column can
still write its rows.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("llm_app", "0013_fundedchatvisitorquota")]

    operations = [
        migrations.AddField(
            model_name="assistantstep",
            name="cached_tokens",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]


# EOF
