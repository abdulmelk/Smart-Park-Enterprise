from django.urls import path

from . import views as v

urlpatterns = [
    path("", v.ReservationList.as_view(), name="reservation_list"),
    path("new/", v.ReservationCreate.as_view(), name="reservation_create"),
    path("<int:pk>/edit/", v.ReservationEdit.as_view(), name="reservation_edit"),
    path("<int:pk>/cancel/", v.ReservationCancel.as_view(), name="reservation_cancel"),
    path("<int:pk>/convert/", v.ReservationConvert.as_view(), name="reservation_convert"),
]
