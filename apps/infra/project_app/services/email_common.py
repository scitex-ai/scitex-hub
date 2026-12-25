"""Shared values for the hand-built HTML mails (one source for every builder)."""

from django.conf import settings

from config import branding

# Get site URL from settings for generating absolute URLs
SITE_URL = getattr(settings, "SITE_URL", "http://127.0.0.1:8000")

# Single source of truth: config/branding.py. Bound here the same way SITE_URL
# is, so the email bodies below can interpolate it like any other value.
CONTACT_EMAIL = branding.CONTACT_EMAIL

# The navy brand mark at the top of every HTML mail (config/branding.py).
EMAIL_HEADER_ICON_URL = f"{SITE_URL}/static/{branding.EMAIL_HEADER_ICON}"
