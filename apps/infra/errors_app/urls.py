from django.urls import path

from . import views

urlpatterns = [
    path("", views.error_list, name="list"),
    path("<int:pk>/", views.error_detail, name="detail"),
    path("<int:pk>/<str:action>/", views.error_action, name="action"),
]
