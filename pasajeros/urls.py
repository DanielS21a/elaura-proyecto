# pasajeros/urls.py
from django.urls import path

from . import views

app_name = "pasajeros"

urlpatterns = [
    path("", views.lista, name="lista"),
]