import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("organizations_app", "0002_add_organization_slug"),
    ]

    operations = [
        migrations.AddField(
            model_name="organization",
            name="service_account",
            field=models.OneToOneField(
                blank=True,
                help_text="The organisation's own account (its Workspace and plan)",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="service_account_of",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
    ]
