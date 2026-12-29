"""Portal services (UI 3.3–4): registration, throttling, public browse/pricing aggregates,
and strictly scoped "my data" reads (UI 4-A).
Browse data is counts-only: no plates, no customer names, no session data ever leave the staff world."""
from datetime import timedelta

from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.customers.models import Customer, Vehicle
from apps.customers.services import validate_plate_unique
from apps.parking.models import ParkingFacility, ParkingSpace
from apps.parking.services import refresh_reserved_spaces
from apps.parksessions.models import ParkingSession
from apps.payments.models import Invoice
from apps.pricing.models import PricingRule
from apps.pricing.services import compute_breakdown
from apps.reservations.models import Reservation

CUSTOMER_GROUP = "Customer"

ESTIMATE_HOURS = (1, 2, 3, 4, 6, 8, 12, 24)      # whitelist for the demo cost estimate


def client_ip(request):
    return request.META.get("REMOTE_ADDR") or "unknown"


def throttle(key, *, limit, period):
    """Fixed-window counter in the cache: increments key and returns True while under the limit."""
    cache.add(key, 0, period)          # creates the window; no-op when it already exists
    return cache.incr(key) <= limit


def throttled(key, *, limit):
    return (cache.get(key) or 0) >= limit


@transaction.atomic
def register_customer(*, username, password, full_name, phone, email="", plate="", vehicle_type=Vehicle.VehicleType.CAR):
    """Create the portal account: User + a NEW linked Customer (+ optional first vehicle).
    Existing customers are never auto-linked — the form collects a fresh customer profile."""
    user = User.objects.create_user(username=username, password=password)
    user.groups.add(Group.objects.get(name=CUSTOMER_GROUP))
    customer = Customer.objects.create(user=user, full_name=full_name, phone=phone, email=email)
    vehicle = None
    if plate:
        vehicle = Vehicle.objects.create(customer=customer, plate_number=plate, vehicle_type=vehicle_type)
    return user, customer, vehicle


def customer_of(user):
    """The Customer record bound to this account (None for staff users)."""
    try:
        return user.customer
    except Customer.DoesNotExist:
        return None


def add_vehicle(customer, plate, vehicle_type):
    """UI 4-E: attach a new vehicle to the customer's own account (same path register_customer uses)."""
    return Vehicle.objects.create(customer=customer, plate_number=validate_plate_unique(plate),
                                  vehicle_type=vehicle_type)


# ------------------------------------------------------------------ browse & pricing (UI 3.5)

def _status_counts(spaces):
    return {st: spaces.filter(status=st).count() for st in ParkingSpace.Status.values}


def _active_rule(facility):
    return PricingRule.objects.filter(parking_facility=facility, is_active=True).first()


def list_facilities():
    """Active facilities with availability counts and the pricing snapshot — counts only, no customer data."""
    # Keep customer-facing availability in sync with reservation expiry, just like the staff parking list.
    refresh_reserved_spaces()
    out = []
    for fac in ParkingFacility.objects.filter(is_active=True):
        spaces = ParkingSpace.objects.filter(parking_zone__parking_level__parking_facility=fac, is_active=True)
        counts = _status_counts(spaces)
        out.append({"facility": fac, "rule": _active_rule(fac), "counts": counts, "total": sum(counts.values())})
    return out


def facility_detail(pk):
    """One active facility: totals + per-level occupancy/availability + the pricing snapshot."""
    refresh_reserved_spaces()
    fac = get_object_or_404(ParkingFacility, pk=pk, is_active=True)
    levels = []
    for level in fac.levels.all():
        spaces = ParkingSpace.objects.filter(parking_zone__parking_level=level, is_active=True)
        counts = _status_counts(spaces)
        total = sum(counts.values())
        levels.append({"level": level, "counts": counts, "total": total,
                       "pct": round(100 * counts["occupied"] / total) if total else 0})
    spaces = ParkingSpace.objects.filter(parking_zone__parking_level__parking_facility=fac, is_active=True)
    counts = _status_counts(spaces)
    return {"facility": fac, "rule": _active_rule(fac), "levels": levels,
            "counts": counts, "total": sum(counts.values())}


def estimate(rule, hours):
    """Demo cost estimate for parking `hours` from now — reuses compute_breakdown (the single pricing source)."""
    now = timezone.now()
    return compute_breakdown(now, now + timedelta(hours=hours), rule.hourly_rate, rule.daily_rate,
                             rule.grace_period_minutes, rule.minimum_fee)


def reservation_estimate(space, start, end):
    """UI 4-C: exact-window cost preview for the booking form. estimate() only covers a fixed hour
    whitelist, so this goes to the same compute_breakdown source with the precise start/end."""
    rule = _active_rule(space.facility)
    if not rule:
        return None
    return compute_breakdown(start, end, rule.hourly_rate, rule.daily_rate,
                             rule.grace_period_minutes, rule.minimum_fee)


# ------------------------------------------------------------------ my data (UI 4-A)

def my_reservations(customer):
    """The customer's own reservations (all statuses, newest first per Meta ordering)."""
    return (Reservation.objects.filter(customer=customer)
            .select_related("vehicle", "parking_space__parking_zone__parking_level__parking_facility"))


def my_sessions(customer):
    """The customer's own parking sessions, reached only through their own vehicles."""
    return (ParkingSession.objects.filter(vehicle__customer=customer)
            .select_related("vehicle", "parking_space__parking_zone__parking_level__parking_facility"))


def my_invoices(customer):
    """The customer's own invoices with the payment and its session preloaded."""
    return (Invoice.objects.filter(customer=customer)
            .select_related("payment__parking_session__vehicle",
                            "payment__parking_session__parking_space__parking_zone__parking_level__parking_facility"))
