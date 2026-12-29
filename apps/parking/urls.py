from django.urls import path

from . import views as v

urlpatterns = [
    path("facilities/", v.FacilityList.as_view(), name="facility_list"),
    path("facilities/new/", v.FacilityEdit.as_view(), name="facility_create"),
    path("facilities/<int:pk>/edit/", v.FacilityEdit.as_view(), name="facility_edit"),
    path("levels/", v.LevelList.as_view(), name="level_list"),
    path("levels/new/", v.LevelEdit.as_view(), name="level_create"),
    path("levels/<int:pk>/edit/", v.LevelEdit.as_view(), name="level_edit"),
    path("zones/", v.ZoneList.as_view(), name="zone_list"),
    path("zones/new/", v.ZoneEdit.as_view(), name="zone_create"),
    path("zones/<int:pk>/edit/", v.ZoneEdit.as_view(), name="zone_edit"),
    path("map/", v.ParkingMapView.as_view(), name="parking_map"),
    path("spaces/", v.SpaceList.as_view(), name="space_list"),
    path("spaces/<int:pk>/info/", v.SpaceInfoView.as_view(), name="space_info"),
    path("spaces/new/", v.SpaceEdit.as_view(), name="space_create"),
    path("spaces/<int:pk>/edit/", v.SpaceEdit.as_view(), name="space_edit"),
]
