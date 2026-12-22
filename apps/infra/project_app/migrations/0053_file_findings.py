"""Tables for the virus scan of project files (``models.file_scan``).

Additive only. Every required column has a database default, and the links to
the project have no database constraint, so the previous release keeps working
after a rollback, deleting a project included.
"""

import django.db.models.deletion
import django.db.models.functions.datetime
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('project_app', '0052_project_slug_history'),
    ]

    operations = [
        migrations.CreateModel(
            name='FileScan',
            fields=[
                ('project', models.OneToOneField(db_constraint=False, on_delete=django.db.models.deletion.CASCADE, primary_key=True, related_name='file_scan', serialize=False, to='project_app.project')),
                ('checked_at', models.DateTimeField(blank=True, null=True)),
                ('finished_at', models.DateTimeField(blank=True, null=True)),
                ('seen', models.BinaryField(db_default=b'', default=bytes)),
                ('not_scanned', models.JSONField(blank=True, db_default={}, default=dict)),
            ],
        ),
        migrations.CreateModel(
            name='FileFinding',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('path_bytes', models.BinaryField(db_default=b'')),
                ('name', models.CharField(db_default='', max_length=255)),
                ('size', models.BigIntegerField(db_default=0)),
                ('mtime_ns', models.BigIntegerField(db_default=0)),
                ('found_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now(), default=django.utils.timezone.now)),
                ('told_at', models.DateTimeField(blank=True, null=True)),
                ('mail_tried_at', models.DateTimeField(blank=True, null=True)),
                ('project', models.ForeignKey(db_constraint=False, on_delete=django.db.models.deletion.CASCADE, related_name='file_findings', to='project_app.project')),
            ],
            options={
                'ordering': ['pk'],
            },
        ),
    ]
