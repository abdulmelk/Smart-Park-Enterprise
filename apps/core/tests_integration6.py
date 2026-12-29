"""Phase 6 end-to-end: reservation -> arrival -> conversion -> exit -> payment -> invoice, checked through
the dashboard, the parking map, the reports and the audit trail at every step."""
import json
from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.dashboard import dashboard_context
from apps.core.models import AuditLog
from apps.core.testing import make_facility, make_space, make_user, make_vehicle
from apps.currency.services import set_rate
from apps.parking.models import ParkingSpace
from apps.parking.services import build_parking_map
from apps.parksessions.models import ParkingSession
from apps.payments.models import Invoice, Payment
from apps.reports import services as rs


def card(ctx, label):
    return next(c for c in ctx["cards"] if str(c["label"]) == label)


class FullLifecycleTest(TestCase):
    def test_reservation_to_invoice_is_consistent_everywhere(self):
        admin, op, cashier = make_user("Admin"), make_user("Operator"), make_user("Cashier")
        set_rate(admin, "13000")
        f, zone = make_facility(); space = make_space(zone, "1"); make_space(zone, "2")
        v = make_vehicle(plate="LIFE 1")
        c = self.client
        fmt = lambda t: timezone.localtime(t).strftime("%Y-%m-%dT%H:%M")
        now = timezone.now()

        # 1. manager-level user books the space (starts in 10 minutes)
        c.force_login(admin)
        r = c.post(reverse("reservation_create"), {"customer": v.customer.pk, "vehicle": v.pk, "parking_space": space.pk,
                                                   "start_time": fmt(now + timedelta(minutes=10)), "end_time": fmt(now + timedelta(hours=3))})
        self.assertEqual(r.status_code, 302)
        self.assertContains(c.get(reverse("reservation_list"), {"phase": "upcoming"}), "LIFE1")

        # 2. vehicle arrives early: operator finds the plate and converts the reservation
        c.force_login(op)
        page = c.get(reverse("session_entry"), {"plate": "life-1"})
        self.assertContains(page, "تحويل الحجز إلى جلسة")
        from apps.reservations.models import Reservation
        res = Reservation.objects.get()
        r = c.post(reverse("reservation_convert", args=[res.pk]))
        s = ParkingSession.objects.get()
        self.assertRedirects(r, reverse("session_detail", args=[s.pk]))

        # 3. map + dashboard reflect the occupied space with the plate
        c.force_login(admin)
        self.assertEqual(build_parking_map()["totals"]["occupied"], 1)
        info = json.loads(c.get(reverse("space_info", args=[space.pk])).content)
        self.assertEqual(info["status"], "occupied"); self.assertIn("LIFE1", dict(info["rows"])["رقم اللوحة"])
        ctx = dashboard_context({}, admin)
        self.assertEqual((card(ctx, "الجلسات النشطة")["value"], card(ctx, "الأماكن المشغولة")["value"]), (1, 1))

        # 4. exit by operator, payment by cashier
        ParkingSession.objects.filter(pk=s.pk).update(entry_time=now - timedelta(minutes=130))
        c.force_login(op); c.post(reverse("session_exit", args=[s.pk]))
        s.refresh_from_db(); self.assertEqual((s.status, str(s.calculated_fee)), ("pending_payment", "30000.00"))
        c.force_login(cashier)
        r = c.post(reverse("session_pay", args=[s.pk]), {"amount": "30000"})
        inv = Invoice.objects.get(); self.assertRedirects(r, reverse("invoice_detail", args=[inv.pk]))

        # 5. everything is consistent afterwards
        space.refresh_from_db(); s.refresh_from_db()
        self.assertEqual((space.status, s.status, str(inv.total_usd), str(inv.exchange_rate)), ("available", "closed", "2.31", "13000.0000"))
        res.refresh_from_db(); self.assertEqual(res.status, "completed")
        c.force_login(admin)
        ctx = dashboard_context({}, admin)
        self.assertIn("30,000", str(card(ctx, "إيراد اليوم")["value"])); self.assertEqual(card(ctx, "الجلسات النشطة")["value"], 0)
        self.assertEqual(rs.REPORTS["daily-revenue"].fn({})["totals"][1], 1)
        self.assertEqual(rs.REPORTS["payments-summary"].fn({})["totals"][1], 1)
        self.assertEqual({a for a in AuditLog.objects.values_list("action", flat=True)},
                         {"RATE_UPDATE", "RES_CREATE", "RES_CONVERT", "ENTRY", "EXIT", "PAYMENT"})
        csv_resp = c.get(reverse("report", args=["payments"]), {"export": "csv"})
        self.assertIn("PAY-", csv_resp.content.decode("utf-8-sig")); self.assertTrue(AuditLog.objects.filter(action="EXPORT").exists())


class DemoDataTest(TestCase):
    def test_seed_demo_produces_a_complete_demo_and_is_idempotent(self):
        from django.test import override_settings
        with override_settings(DEBUG=True):            # seed_demo is debug-only since UI 5.1 (runner forces DEBUG=False)
            call_command("seed_demo", verbosity=0)
        admin = make_user("Admin")
        from apps.reservations.models import Reservation
        phases = {r.phase() for r in Reservation.objects.all()}
        self.assertTrue({"upcoming", "active", "cancelled"} <= phases, phases)
        self.assertGreater(Payment.objects.count(), 3)
        self.assertEqual(ParkingSession.objects.filter(status="pending_payment").count(), 1)
        before = (ParkingSpace.objects.count(), Payment.objects.count())
        with override_settings(DEBUG=True):
            call_command("seed_demo", verbosity=0)
        self.assertEqual((ParkingSpace.objects.count(), Payment.objects.count()), before)
        ctx = dashboard_context({}, admin)
        self.assertTrue(ctx["charts"]["daily"]["has_data"] and ctx["charts"]["distribution"]["has_data"])
        self.client.force_login(admin)
        for name in ("dashboard", "parking_map", "reservation_list", "sessions_active", "reports_index"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
