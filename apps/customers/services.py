from django.utils.translation import gettext_lazy as _
from django.core.exceptions import ValidationError
from django.db.models import Q

from apps.core.services import normalize_plate

from .models import Customer, Vehicle


def search_customers(q):
    qs = Customer.objects.all()
    if q:
        qs = qs.filter(Q(full_name__icontains=q) | Q(phone__icontains=q) |
                       Q(vehicles__plate_number__icontains=normalize_plate(q) or q)).distinct()
    return qs


def search_vehicles(q):
    qs = Vehicle.objects.select_related("customer")
    if q:
        qs = qs.filter(Q(plate_number__icontains=normalize_plate(q) or q) | Q(customer__full_name__icontains=q)
                       | Q(customer__phone__icontains=q))
    return qs


def validate_vehicle_owner(vehicle, customer):
    if vehicle.customer_id != customer.pk:
        raise ValidationError(_("السيارة لا تخص هذا العميل."))


def validate_plate_unique(plate, exclude_pk=None):
    norm = normalize_plate(plate)
    if not norm:
        raise ValidationError(_("رقم اللوحة مطلوب."))
    qs = Vehicle.objects.filter(plate_number=norm)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    if qs.exists():
        raise ValidationError(_("رقم اللوحة مسجل مسبقًا."))
    return norm
