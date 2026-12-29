from django.urls import path

from . import views as v

urlpatterns = [
    path("", v.PricingList.as_view(), name="pricing_list"),
    path("new/", v.PricingEdit.as_view(), name="pricing_create"),
    path("<int:pk>/edit/", v.PricingEdit.as_view(), name="pricing_edit"),
]
