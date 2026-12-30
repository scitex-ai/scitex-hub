from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("auth_app", "0020_oauth_connector_client")]

    operations = [
        migrations.AlterField(
            model_name="loginhistory",
            name="login_method",
            field=models.CharField(
                choices=[
                    ("email", "Email/Password"),
                    ("google", "Google OAuth"),
                    ("github", "GitHub OAuth"),
                    ("visitor", "Visitor Account"),
                    ("passkey", "Passkey"),
                    ("other", "Other"),
                ],
                default="email",
                max_length=20,
            ),
        ),
    ]
