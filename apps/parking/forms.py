from django.utils.translation import gettext_lazy as _
from django import forms

from apps.core.forms import BModelForm
from .models import ParkingFacility, ParkingLevel, ParkingSpace, ParkingZone


class FacilityForm(BModelForm):
    class Meta:
        model = ParkingFacility
        fields = ["name", "code", "address", "description", "is_active"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}


class LevelForm(BModelForm):
    class Meta:
        model = ParkingLevel
        fields = ["parking_facility", "name", "level_number"]


class ZoneForm(BModelForm):
    class Meta:
        model = ParkingZone
        fields = ["parking_level", "name", "code"]


class SpaceForm(BModelForm):
    class Meta:
        model = ParkingSpace
        fields = ["parking_zone", "space_number", "space_type", "status", "is_active"]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        S = ParkingSpace.Status
        # occupied / reserved are system-managed; only available <-> maintenance by hand
        self.fields["status"].choices = [(S.AVAILABLE, _("متاح")), (S.MAINTENANCE, _("صيانة"))]
        if self.instance.pk and self.instance.status in (S.OCCUPIED, S.RESERVED):
            self.fields["status"].disabled = True
            self.fields["status"].choices = [(self.instance.status, self.instance.get_status_display())]
            self.fields["status"].help_text = _("الحالة تُدار تلقائيًا أثناء الإشغال/الحجز.")
