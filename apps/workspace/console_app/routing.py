"""
WebSocket routing for Console Workspace
"""

from django.urls import path

from .services.jupyter_lab._proxy_ws import JupyterProxyConsumer
from .views import terminal

websocket_urlpatterns = [
    path("ws/console/terminal/", terminal.TerminalConsumer.as_asgi()),
    # Project JupyterLab (kernels, terminals, events): owner/member only.
    path(
        "<str:username>/<slug:slug>/jupyter/<path:rest>",
        JupyterProxyConsumer.as_asgi(),
    ),
]
