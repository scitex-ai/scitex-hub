"""WebSocket routing for LLM app."""

from django.urls import path

from .consumers import PageStepsConsumer

websocket_urlpatterns = [
    path("ws/llm/page-steps/", PageStepsConsumer.as_asgi()),
]
