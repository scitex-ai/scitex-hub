"""The key a person's computer showed (``RemoteCredential.host_key``).

Additive, with a database default: the previous release keeps working after a
rollback. A connection stored before has none and shows it at the next test.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("project_app", "0056_comment_level"),
    ]

    operations = [
        migrations.AddField(
            model_name="remotecredential",
            name="host_key",
            field=models.TextField(
                blank=True,
                db_default="",
                default="",
                help_text="Key the remote system showed (type and key), compared at every connection",
            ),
        ),
    ]
