"""The address of a person that others may see.

It goes into every commit the Hub makes, and a commit is copied with the project.
"""


def public_address(user) -> str:
    """The account's address if its owner shows it, else one that reaches nobody."""
    from config.branding import CONTACT_DOMAIN

    email = (user.email or "").strip()
    if email and getattr(getattr(user, "profile", None), "show_email", False):
        return email
    return f"{user.username}@users.noreply.{CONTACT_DOMAIN}"


# EOF
