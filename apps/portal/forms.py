from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.validators import RegexValidator
from django.utils.translation import gettext_lazy as _

from apps.core.forms import BForm, BModelForm, DateTimeLocalInput
from apps.customers.models import Customer, Vehicle
from apps.customers.services import validate_plate_unique
from apps.parking.models import ParkingFacility, ParkingLevel, ParkingSpace
from apps.parking.services import refresh_reserved_spaces


class CustomerRegisterForm(BForm):
    username = forms.CharField(label=_("اسم المستخدم"), max_length=150)
    password1 = forms.CharField(label=_("كلمة المرور"), widget=forms.PasswordInput)
    password2 = forms.CharField(label=_("تأكيد كلمة المرور"), widget=forms.PasswordInput)
    full_name = forms.CharField(label=_("الاسم الكامل"), max_length=150)
    phone = forms.CharField(label=_("الهاتف"), max_length=30, validators=[
        RegexValidator(r"^[0-9+\-\s]{6,30}$", _("رقم هاتف غير صالح"))])
    email = forms.EmailField(label=_("البريد"), required=False)
    plate_number = forms.CharField(label=_("رقم اللوحة (اختياري)"), max_length=20, required=False)
    vehicle_type = forms.ChoiceField(label=_("النوع"), choices=Vehicle.VehicleType.choices, initial=Vehicle.VehicleType.CAR)

    def clean_username(self):
        username = self.cleaned_data["username"]
        if User.objects.filter(username=username).exists():
            raise forms.ValidationError(_("اسم المستخدم مستخدم مسبقًا."))
        return username

    def clean_password1(self):
        pw = self.cleaned_data["password1"]
        validate_password(pw)
        return pw

    def clean_plate_number(self):
        plate = self.cleaned_data["plate_number"]
        return validate_plate_unique(plate) if plate else ""

    def clean(self):
        data = super().clean()
        if data.get("password1") and data.get("password2") and data["password1"] != data["password2"]:
            self.add_error("password2", _("كلمتا المرور غير متطابقتين."))
        return data


class PortalReservationForm(BForm):
    """UI 4-C: booking form scoped to the customer's own vehicles and to available spaces.
    facility/level drive a server-side cascade (no JS required): each GET refresh narrows the space list.
    Business rules (overlap, window, occupancy, ownership) are enforced again by create_reservation."""
    facility = forms.ModelChoiceField(label=_("الموقف"), queryset=ParkingFacility.objects.none())
    level = forms.ModelChoiceField(label=_("المستوى"), queryset=ParkingLevel.objects.none(), required=False)
    parking_space = forms.ModelChoiceField(label=_("المكان"), queryset=ParkingSpace.objects.none())
    vehicle = forms.ModelChoiceField(label=_("السيارة"), queryset=Vehicle.objects.none())
    start_time = forms.DateTimeField(label=_("البداية"), widget=DateTimeLocalInput(), input_formats=["%Y-%m-%dT%H:%M"])
    end_time = forms.DateTimeField(label=_("النهاية"), widget=DateTimeLocalInput(), input_formats=["%Y-%m-%dT%H:%M"])

    def __init__(self, *a, customer=None, **kw):
        super().__init__(*a, **kw)
        self.fields["facility"].widget.attrs["data-portal-cascade"] = "1"
        self.fields["level"].widget.attrs["data-portal-cascade"] = "1"
        facilities = ParkingFacility.objects.filter(is_active=True).order_by("name")
        self.fields["facility"].queryset = facilities
        if customer is not None:
            self.fields["vehicle"].queryset = customer.vehicles.all()
        self.fields["vehicle"].label_from_instance = lambda v: v.plate_number

        # Refresh expired reservations before building the available-space queryset. The staff
        # parking list already did this; without it, customers could see stale "reserved" states.
        refresh_reserved_spaces()

        src = self.data if self.is_bound else self.initial
        facility_id = (src or {}).get("facility")
        if not facility_id and not self.is_bound:
            first_facility = facilities.first()
            if first_facility:
                facility_id = str(first_facility.pk)
                self.initial.setdefault("facility", first_facility.pk)

        level_id = (src or {}).get("level")
        self.fields["level"].queryset = (ParkingLevel.objects.filter(parking_facility_id=facility_id)
                                         if facility_id else ParkingLevel.objects.none())
        spaces = ParkingSpace.objects.filter(
            is_active=True, status=ParkingSpace.Status.AVAILABLE,
            parking_zone__parking_level__parking_facility__is_active=True)
        if level_id:
            spaces = spaces.filter(parking_zone__parking_level_id=level_id)
        elif facility_id:
            spaces = spaces.filter(parking_zone__parking_level__parking_facility_id=facility_id)
        else:
            # Defensive fallback: do not render an empty list when no facility is selected.
            spaces = spaces
        self.fields["parking_space"].queryset = spaces.select_related(
            "parking_zone__parking_level__parking_facility")
        self.fields["parking_space"].label_from_instance = lambda s: (
            f"{s.parking_zone.parking_level.parking_facility.name} / "
            f"{s.parking_zone.parking_level.name} / {s}")

    def clean(self):
        data = super().clean()
        start, end = data.get("start_time"), data.get("end_time")
        if start and end and end <= start:          # early UX feedback; the service enforces it authoritatively
            self.add_error("end_time", _("وقت النهاية يجب أن يكون بعد البداية."))
        return data


class CustomerProfileForm(BModelForm):
    """UI 4-E: profile fields the customer may edit on their own linked Customer record."""
    class Meta:
        model = Customer
        fields = ["full_name", "phone", "email"]


class PortalVehicleForm(BForm):
    """UI 4-E: register an extra vehicle on the customer's own account."""
    plate_number = forms.CharField(label=_("رقم اللوحة"), max_length=20)
    vehicle_type = forms.ChoiceField(label=_("النوع"), choices=Vehicle.VehicleType.choices,
                                     initial=Vehicle.VehicleType.CAR)

    def clean_plate_number(self):
        return validate_plate_unique(self.cleaned_data["plate_number"])   # service re-checks on save path
