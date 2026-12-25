from django.urls import path

from . import capacity_view, views
from .credits import views as credit_views

urlpatterns = [
    path("api-capacity/", capacity_view.api_capacity, name="api_capacity"),
    path("", views.spend_settings, name="settings"),
    path("cap/", views.set_cap, name="set_cap"),
    path("cancel/", views.cancel_within_window, name="cancel_within_window"),
    path("api/status/", views.status_api, name="status_api"),
    path("credits/buy/", credit_views.buy_credits, name="buy_credits"),
]
