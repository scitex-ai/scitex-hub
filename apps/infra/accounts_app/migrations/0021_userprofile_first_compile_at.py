# Generated for the Umami funnel's first_compile event (2026-12-15)

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts_app", "0020_guest_access"),
    ]

    operations = [
        migrations.AddField(
            model_name="userprofile",
            name="first_compile_at",
            field=models.DateTimeField(
                blank=True,
                help_text="When this account first compiled a manuscript successfully",
                null=True,
            ),
        ),
    ]
