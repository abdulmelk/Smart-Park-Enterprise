from django.urls import path

from . import views as v

urlpatterns = [
    path("", v.CustomerList.as_view(), name="customer_list"),
    path("new/", v.CustomerEdit.as_view(), name="customer_create"),
    path("<int:pk>/", v.CustomerDetail.as_view(), name="customer_detail"),
    path("<int:pk>/edit/", v.CustomerEdit.as_view(), name="customer_edit"),
    path("vehicles/", v.VehicleList.as_view(), name="vehicle_list"),
    path("vehicles/new/", v.VehicleEdit.as_view(), name="vehicle_create"),
    path("vehicles/<int:pk>/edit/", v.VehicleEdit.as_view(), name="vehicle_edit"),
]
