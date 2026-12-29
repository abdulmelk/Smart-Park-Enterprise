"""Demo data: users per role, 2 facilities, levels/zones/spaces, pricing, customers, vehicles, a few sessions."""
import logging
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

from apps.core.roles import setup_roles
from apps.currency.services import set_rate
from apps.customers.models import Customer, Vehicle
from apps.parking.models import ParkingFacility, ParkingLevel, ParkingSpace, ParkingZone
from apps.parksessions import services as sess
from apps.payments import services as pay
from apps.pricing.models import PricingRule
from apps.reservations import services as resv

DEMO_PASSWORD = "Demo@12345"
USERS = [("admin", "Admin", "مدير", "النظام"), ("manager", "Manager", "المدير", "العام"),
         ("operator", "Operator", "المشغل", "أحمد"), ("cashier", "Cashier", "أمين", "الصندوق")]
CUSTOMERS = [("علي حسن", "0933111001", "حلب1001"), ("سارة محمد", "0944111002", "دمشق1002"),
             ("كريم يوسف", "0955111003", "حمص1003"), ("نور الدين", "0966111004", "حماة1004"),
             ("ليلى أحمد", "0933111005", "اللاذقية1005"), ("عمر خالد", "0944111006", "طرطوس1006"),
             ("هدى سعيد", "0955111007", "إدلب1007"), ("زياد فارس", "0966111008", "درعا1008")]


class Command(BaseCommand):
    help = "Load demo data (idempotent for users/structure; sessions only on first run)"

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true",
                            help="Run even when DJANGO_DEBUG=0. Only for disposable environments.")

    @transaction.atomic
    def handle(self, *a, **kw):
        if not settings.DEBUG and not kw["force"]:
            logger.warning("seed_demo refused: DEBUG=0 without --force")   # security-relevant: demo accounts stay out of production
            raise CommandError("seed_demo is demo-only and refuses to run with DJANGO_DEBUG=0 "
                               "(it would create the well-known demo accounts). Use --force on a disposable environment.")
        setup_roles()
        users = {}
        for username, role, first, last in USERS:
            u, created = User.objects.get_or_create(username=username, defaults={"first_name": first, "last_name": last})
            if created:
                u.set_password(DEMO_PASSWORD)
                u.save()
            u.groups.set([Group.objects.get(name=role)])
            users[username] = u

        # Keep the known demo records Syrian-localized even when seed_demo is re-run
        # against a database created by an earlier release. Do not rewrite user-created facilities.
        demo_locations = {
            "MAIN": ("موقف حلب المركزي", "حلب، سوريا — حي العزيزية"),
            "VIP": ("موقف دمشق - المزة", "دمشق، سوريا — المزة"),
        }
        for code, (name, address) in demo_locations.items():
            ParkingFacility.objects.filter(code=code).update(name=name, address=address)

        # Migrate only the exact old demo sample identifiers; never touch customer-entered records.
        legacy_demo = [
            ("07701110001", "0933111001", "BGD1001", "حلب1001"),
            ("07701110002", "0944111002", "BGD1002", "دمشق1002"),
            ("07701110003", "0955111003", "BGD1003", "حمص1003"),
            ("07701110004", "0966111004", "BGD1004", "حماة1004"),
            ("07701110005", "0933111005", "BGD1005", "اللاذقية1005"),
            ("07701110006", "0944111006", "BGD1006", "طرطوس1006"),
            ("07701110007", "0955111007", "BGD1007", "إدلب1007"),
            ("07701110008", "0966111008", "BGD1008", "درعا1008"),
        ]
        for old_phone, new_phone, old_plate, new_plate in legacy_demo:
            Customer.objects.filter(phone=old_phone).update(phone=new_phone)
            Vehicle.objects.filter(plate_number=old_plate).update(plate_number=new_plate)

        if ParkingFacility.objects.exists():
            self.stdout.write("Demo structure already exists; Syrian demo locations refreshed; skipping new demo records.")
            return

        # Demo exchange rate (SYP per 1 USD). Managers/admins set the real value from the "Exchange rates" page.
        set_rate(users["admin"], Decimal("13000"), "سعر تجريبي")
        for code, name, rate in (("MAIN", "موقف حلب المركزي", "15000"), ("VIP", "موقف دمشق - المزة", "30000")):
            address = "حلب، سوريا — حي العزيزية" if code == "MAIN" else "دمشق، سوريا — المزة"
            fac = ParkingFacility.objects.create(name=name, code=code, address=address)
            PricingRule.objects.create(parking_facility=fac, hourly_rate=Decimal(rate), daily_rate=Decimal(rate) * 8,
                                       grace_period_minutes=15, minimum_fee=Decimal(rate))
            for lv in (0, 1):
                level = ParkingLevel.objects.create(parking_facility=fac, name=f"المستوى {lv}", level_number=lv)
                for zc in ("A", "B"):
                    zone = ParkingZone.objects.create(parking_level=level, name=f"المنطقة {zc}", code=f"{code[0]}{lv}{zc}")
                    for n in range(1, 6):
                        ParkingSpace.objects.create(
                            parking_zone=zone, space_number=f"{n:02d}",
                            space_type=ParkingSpace.SpaceType.DISABLED if n == 1 else ParkingSpace.SpaceType.STANDARD)
        ParkingSpace.objects.filter(space_number="05", parking_zone__code="M1B").update(status="maintenance")

        vehicles = []
        for name, phone, plate in CUSTOMERS:
            c = Customer.objects.create(full_name=name, phone=phone)
            vehicles.append(Vehicle.objects.create(customer=c, plate_number=plate))

        op, cashier = users["operator"], users["cashier"]
        now = timezone.now()
        spaces = list(ParkingSpace.objects.filter(status="available").order_by("id")[:8])
        # historical closed sessions (revenue charts)
        for i, mins in enumerate((50, 130, 200, 95, 400)):
            s = sess.register_entry(op, vehicles[i], spaces[i], now - timedelta(days=i % 4, minutes=mins + 5))
            fee = sess.preview_fee(s, s.entry_time + timedelta(minutes=mins))
            pay.pay_and_close(cashier, s, fee, now=s.entry_time + timedelta(minutes=mins))
        # currently parked + one pending payment
        s1 = sess.register_entry(op, vehicles[5], spaces[5], now - timedelta(minutes=95))
        s2 = sess.register_entry(op, vehicles[6], spaces[6], now - timedelta(minutes=40))
        s3 = sess.register_entry(op, vehicles[7], spaces[7], now - timedelta(minutes=70))
        sess.request_exit(op, s3, now - timedelta(minutes=2))
        # future reservation
        free = ParkingSpace.objects.filter(status="available").exclude(status="maintenance").first()
        resv.create_reservation(users["manager"], vehicles[0].customer, vehicles[0], free,
                                now + timedelta(hours=3), now + timedelta(hours=5), now)
        # a reservation that is active right now (demonstrates "convert to session" from the entry page)
        # and a cancelled one (shows the Cancelled state in the reservations list)
        free2 = list(ParkingSpace.objects.filter(status="available").order_by("id")[:2])
        resv.create_reservation(users["manager"], vehicles[3].customer, vehicles[3], free2[0],
                                now - timedelta(minutes=5), now + timedelta(hours=2), now)
        cancelled = resv.create_reservation(users["manager"], vehicles[4].customer, vehicles[4], free2[1],
                                            now + timedelta(hours=6), now + timedelta(hours=8), now)
        resv.cancel_reservation(users["manager"], cancelled, now)
        self.stdout.write(self.style.SUCCESS(
            f"Demo data loaded. Users: admin/manager/operator/cashier, password: {DEMO_PASSWORD}"))
