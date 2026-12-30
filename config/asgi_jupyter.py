"""ASGI entry point of the JupyterLab gateway (notebook site; design 6.3).

Run as its own process/container, e.g.
``daphne -b 0.0.0.0 -p 8001 config.asgi_jupyter:application``.
It serves ONLY the hand-off endpoint and the session relay. No hub URL,
session or auth middleware is mounted here, so a request on the notebook
site cannot reach a hub view even through a routing mistake.
"""

import os

import django

settings_module = os.getenv("SCITEX_HUB_DJANGO_SETTINGS_MODULE") or "config.settings"
os.environ.setdefault("DJANGO_SETTINGS_MODULE", settings_module)
django.setup()

from apps.workspace.console_app.services.jupyter_lab.gateway import application  # noqa: E402,F401
