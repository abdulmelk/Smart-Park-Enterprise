"""Shared test factories."""
from decimal import Decimal
from itertools import count

from django.contrib.auth.models import Group, User

from apps.customers.models import Customer, Vehicle
from apps.parking.models import ParkingFacility, ParkingLevel, ParkingSpace, ParkingZone
from apps.pricing.models import PricingRule

_n = count(1)


def make_user(role="Admin", username=None):
    u = User.objects.create_user(username or f"{role.lower()}{next(_n)}", password="Pass12345!x")
    u.groups.add(Group.objects.get(name=role))
    return u


def make_facility(hourly="10000", daily="100000", grace=15, minimum="0"):
    n = next(_n)
    f = ParkingFacility.objects.create(name=f"Lot {n}", code=f"F{n}")
    lvl = ParkingLevel.objects.create(parking_facility=f, name="Ground", level_number=0)
    zone = ParkingZone.objects.create(parking_level=lvl, name="Zone A", code="A")
    PricingRule.objects.create(parking_facility=f, hourly_rate=Decimal(hourly), daily_rate=Decimal(daily),
                               grace_period_minutes=grace, minimum_fee=Decimal(minimum))
    return f, zone


def make_space(zone, number=None, **kw):
    return ParkingSpace.objects.create(parking_zone=zone, space_number=number or f"S{next(_n)}", **kw)


def make_vehicle(customer=None, plate=None):
    customer = customer or Customer.objects.create(full_name=f"Customer {next(_n)}", phone="0770000000")
    return Vehicle.objects.create(customer=customer, plate_number=plate or f"PL{next(_n)}")
