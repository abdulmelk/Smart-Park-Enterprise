from django.urls import path

from . import views

urlpatterns = [path("", views.CurrencyPage.as_view(), name="currency")]
