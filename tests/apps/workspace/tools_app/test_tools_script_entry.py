"""The tools' page scripts are platform Vite entries, not dev-installed apps.

Treated as a dev app, the password page loaded its script from a Vite dev
server in development and printed "missing entry" in production, so the page
showed an empty box and a Copy button that copied nothing.
"""

from apps.infra.public_app.templatetags.vite import _is_dev_app_entry


def test_the_password_script_is_served_as_a_platform_entry():
    # Arrange
    entry = "tools_app/password-generator"
    # Act
    is_dev_app = _is_dev_app_entry(entry)
    # Assert
    assert is_dev_app is False
