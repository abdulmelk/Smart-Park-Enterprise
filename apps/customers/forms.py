from django import forms

from apps.core.forms import BModelForm
from .models import Customer, Vehicle
from .services import validate_plate_unique


class CustomerForm(BModelForm):
    class Meta:
        model = Customer
        fields = ["full_name", "phone", "email", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}


class VehicleForm(BModelForm):
    class Meta:
        model = Vehicle
        fields = ["customer", "plate_number", "vehicle_type", "color"]

    def clean_plate_number(self):
        return validate_plate_unique(self.cleaned_data["plate_number"], self.instance.pk)
