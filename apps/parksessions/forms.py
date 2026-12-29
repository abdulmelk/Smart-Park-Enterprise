from django.utils.translation import gettext_lazy as _
from django import forms

from apps.core.forms import BForm
from apps.core.services import normalize_plate
from apps.customers.models import Vehicle
from apps.parking.models import ParkingSpace
from apps.parking.services import refresh_reserved_spaces


class EntryForm(BForm):
    plate_number = forms.CharField(label=_("رقم اللوحة"), max_length=20)
    parking_space = forms.ModelChoiceField(label=_("المكان"), queryset=ParkingSpace.objects.none(),
                                           empty_label=_("— اختر مكانًا —"))

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        refresh_reserved_spaces()
        qs = ParkingSpace.objects.filter(
            is_active=True, parking_zone__parking_level__parking_facility__is_active=True,
            status__in=[ParkingSpace.Status.AVAILABLE, ParkingSpace.Status.RESERVED],
        ).select_related("parking_zone__parking_level__parking_facility")
        self.fields["parking_space"].queryset = qs
        def _label(s):
            suffix = _(" - محجوز") if s.status == "reserved" else ""
            return f"{s.facility.code} / {s.parking_zone.parking_level.name} / {s} ({s.get_space_type_display()}{suffix})"
        self.fields["parking_space"].label_from_instance = _label

    def clean_plate_number(self):
        plate = normalize_plate(self.cleaned_data["plate_number"])
        try:
            self.vehicle = Vehicle.objects.select_related("customer").get(plate_number=plate)
        except Vehicle.DoesNotExist:
            raise forms.ValidationError(_("السيارة غير مسجلة. يرجى تسجيلها أولًا عبر مدير النظام."))
        return plate


class ConfirmForm(BForm):
    """Empty form used for POST-only confirmations (CSRF protected)."""


class PayForm(BForm):
    amount = forms.DecimalField(label=_("المبلغ المستلم"), max_digits=12, decimal_places=2, min_value=0)
