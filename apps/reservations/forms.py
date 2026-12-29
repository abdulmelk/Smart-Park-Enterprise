from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.forms import BForm, DateTimeLocalInput
from apps.customers.models import Customer, Vehicle
from apps.parking.models import ParkingSpace


class ReservationForm(BForm):
    customer = forms.ModelChoiceField(label=_("العميل"), queryset=Customer.objects.all())
    vehicle = forms.ModelChoiceField(label=_("السيارة"), queryset=Vehicle.objects.select_related("customer"))
    parking_space = forms.ModelChoiceField(label=_("المكان"), queryset=ParkingSpace.objects.none())
    start_time = forms.DateTimeField(label=_("البداية"), widget=DateTimeLocalInput(), input_formats=["%Y-%m-%dT%H:%M"])
    end_time = forms.DateTimeField(label=_("النهاية"), widget=DateTimeLocalInput(), input_formats=["%Y-%m-%dT%H:%M"])

    def __init__(self, *a, reservation=None, **kw):
        super().__init__(*a, **kw)
        self.fields["vehicle"].label_from_instance = lambda v: f"{v.plate_number} — {v.customer.full_name}"
        self.fields["parking_space"].queryset = ParkingSpace.objects.filter(
            is_active=True, parking_zone__parking_level__parking_facility__is_active=True
        ).exclude(status=ParkingSpace.Status.MAINTENANCE).select_related("parking_zone__parking_level__parking_facility")
        self.fields["parking_space"].label_from_instance = lambda s: f"{s.facility.code} / {s}"
        if reservation is not None and reservation.phase() == "active":
            for name in ("customer", "vehicle", "parking_space", "start_time"):   # started: only the end can change
                self.fields[name].disabled = True
            self.fields["end_time"].help_text = _("الحجز بدأ بالفعل: يمكن تعديل وقت النهاية فقط.")
        self._style()
