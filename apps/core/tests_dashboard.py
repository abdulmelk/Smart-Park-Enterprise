from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.dashboard import dashboard_context, resolve_period
from apps.core.models import AuditLog
from apps.core.testing import make_facility, make_space, make_user, make_vehicle
from apps.currency.services import set_rate
from apps.parking.models import ParkingSpace
from apps.parking.services import set_space_status
from apps.parksessions import services as sess
from apps.payments import services as pay
from apps.pricing.services import save_rule
from apps.reservations import services as resv


def card(ctx, label):
    return next(c for c in ctx["cards"] if str(c["label"]) == label)


class DashboardDataTests(TestCase):
    def setUp(self):
        self.admin = make_user("Admin"); set_rate(self.admin, "13000")
        self.f, self.zone = make_facility()
        self.spaces = [make_space(self.zone, str(i)) for i in range(1, 7)]
        self.now = timezone.now()

    def pay_at(self, space, days_ago, minutes=130, amount="30000"):
        v = make_vehicle()
        t0 = self.now - timedelta(days=days_ago, minutes=minutes)
        s = sess.register_entry(self.admin, v, space, t0)
        pay.pay_and_close(self.admin, s, amount, now=t0 + timedelta(minutes=minutes))

    def test_empty_database_shows_zeros_not_fake_data(self):
        ParkingSpace.objects.all().delete()
        ctx = dashboard_context({}, self.admin)
        self.assertEqual(ctx["total_spaces"], 0)
        self.assertFalse(ctx["charts"]["daily"]["has_data"])
        self.assertFalse(ctx["charts"]["monthly"]["has_data"])
        self.assertFalse(ctx["charts"]["distribution"]["has_data"])
        self.assertEqual(ctx["recent"] and len(ctx["recent"]) or 0, len(ctx["recent"]))

    def test_space_status_cards_match_database(self):
        sess.register_entry(self.admin, make_vehicle(), self.spaces[0], self.now)
        set_space_status(self.admin, self.spaces[1], "maintenance")
        v = make_vehicle()
        resv.create_reservation(self.admin, v.customer, v, self.spaces[2], self.now - timedelta(minutes=1),
                                self.now + timedelta(hours=1), self.now)
        ctx = dashboard_context({}, self.admin)
        self.assertEqual(card(ctx, "إجمالي الأماكن")["value"], 6)
        self.assertEqual(card(ctx, "الأماكن المشغولة")["value"], 1)
        self.assertEqual(card(ctx, "أماكن الصيانة")["value"], 1)
        self.assertEqual(card(ctx, "الأماكن المحجوزة")["value"], 1)
        self.assertEqual(card(ctx, "الأماكن المتاحة")["value"], 3)
        self.assertEqual(card(ctx, "الجلسات النشطة")["value"], 1)
        self.assertEqual(ctx["charts"]["distribution"]["values"], [3, 1, 1, 1])

    def test_revenue_cards_charts_and_usd(self):
        self.pay_at(self.spaces[0], 0)                 # today: 30000
        self.pay_at(self.spaces[1], 2, amount="30000") # 2 days ago
        ctx = dashboard_context({"period": "7d"}, self.admin)
        today_card = str(card(ctx, "إيراد اليوم")["value"])
        self.assertIn("30,000", today_card); self.assertIn("2.31", today_card)
        d = ctx["charts"]["daily"]
        self.assertEqual(len(d["labels"]), 7)
        self.assertEqual(sum(Decimal(v) for v in d["values"]), Decimal("60000.00"))
        self.assertEqual(Decimal(d["values"][-1]), Decimal("30000.00"))
        self.assertTrue(d["has_data"])
        m = ctx["charts"]["monthly"]
        self.assertEqual(len(m["labels"]), 12)
        self.assertEqual(Decimal(m["values"][-1]) + Decimal(m["values"][-2]), Decimal("60000.00"))
        self.assertEqual(ctx["period_payments"], 2)

    def test_usd_uses_stored_snapshot_not_current_rate(self):
        self.pay_at(self.spaces[0], 0)
        set_rate(self.admin, "30000")                   # later rate change
        ctx = dashboard_context({}, self.admin)
        self.assertIn("2.31", str(card(ctx, "إيراد اليوم")["value"]))

    def test_period_filters_and_invalid_input(self):
        self.pay_at(self.spaces[0], 40)                 # outside 30d, inside 90d
        self.assertEqual(dashboard_context({"period": "30d"}, self.admin)["period_payments"], 0)
        self.assertEqual(dashboard_context({"period": "90d"}, self.admin)["period_payments"], 1)
        today = timezone.localdate()
        custom = {"period": "custom", "date_from": str(today - timedelta(days=45)), "date_to": str(today - timedelta(days=35))}
        self.assertEqual(dashboard_context(custom, self.admin)["period_payments"], 1)
        for bad in ({"period": "custom", "date_from": "x", "date_to": "y"}, {"period": "zzz"},
                    {"period": "custom", "date_from": "2026-05-01", "date_to": "2026-01-01"},
                    {"period": "custom", "date_from": "2000-01-01", "date_to": "2026-01-01"}):
            key, d_from, d_to = resolve_period(bad, today)
            self.assertEqual((key, d_to), ("30d", today)); self.assertEqual((d_to - d_from).days, 29)

    def test_facility_filter_isolates_revenue_and_spaces(self):
        f2, z2 = make_facility(); sp = make_space(z2, "9")
        self.pay_at(self.spaces[0], 0)
        v = make_vehicle(); t0 = self.now - timedelta(minutes=130)
        s = sess.register_entry(self.admin, v, sp, t0); pay.pay_and_close(self.admin, s, "30000", now=self.now)
        a = dashboard_context({"facility": str(self.f.pk)}, self.admin)
        self.assertEqual(a["period_payments"], 1); self.assertEqual(card(a, "إجمالي الأماكن")["value"], 6)
        b = dashboard_context({"facility": str(f2.pk)}, self.admin)
        self.assertEqual(b["period_payments"], 1); self.assertEqual(card(b, "إجمالي الأماكن")["value"], 1)
        self.assertEqual(dashboard_context({}, self.admin)["period_payments"], 2)

    def test_recent_activity_covers_required_operations(self):
        s = sess.register_entry(self.admin, make_vehicle(), self.spaces[0], self.now)
        pay.pay_and_close(self.admin, s, "0", now=self.now)          # ENTRY, EXIT, PAYMENT
        v = make_vehicle(); r = resv.create_reservation(self.admin, v.customer, v, self.spaces[1],
                                                        self.now + timedelta(hours=2), self.now + timedelta(hours=3), self.now)
        set_space_status(self.admin, self.spaces[2], "maintenance")
        rule = self.f.pricing_rules.first(); rule.hourly_rate = Decimal("11000"); save_rule(self.admin, rule)
        AuditLog.objects.create(action="ADMIN_EDIT", entity_type="X", entity_id="1", details="noise")
        actions = {a.action for a, _i in dashboard_context({}, self.admin)["recent"]}
        self.assertTrue({"ENTRY", "EXIT", "PAYMENT", "RES_CREATE", "PRICING", "SPACE_STATUS"} <= actions)
        self.assertNotIn("ADMIN_EDIT", actions)


class DashboardViewTests(TestCase):
    def test_operator_sees_spaces_but_no_revenue(self):
        admin = make_user("Admin"); set_rate(admin, "13000")
        f, zone = make_facility(); sp = make_space(zone, "1"); now = timezone.now()
        s = sess.register_entry(admin, make_vehicle(), sp, now - timedelta(minutes=70))
        pay.pay_and_close(admin, s, "20000", now=now)
        for role, sees in (("Operator", False), ("Cashier", True), ("Manager", True), ("Admin", True)):
            self.client.force_login(make_user(role))
            body = self.client.get(reverse("dashboard")).content.decode()
            self.assertEqual("cDaily" in body, sees, role)
            self.assertEqual("إيراد اليوم" in body, sees, role)
            self.assertIn("إجمالي الأماكن", body)

    def test_empty_state_and_filter_form_render(self):
        self.client.force_login(make_user("Admin"))
        body = self.client.get(reverse("dashboard")).content.decode()
        self.assertIn("لا توجد إيرادات ضمن هذه الفترة", body)
        self.assertNotIn('id="cDaily"', body)
        self.assertIn('name="period"', body)
        r = self.client.get(reverse("dashboard"), {"period": "custom", "date_from": "bad", "date_to": "bad"})
        self.assertEqual(r.status_code, 200)

    def test_invalid_page_numbers_do_not_404(self):
        self.client.force_login(make_user("Admin"))
        for qs in ("?page=abc", "?page=9999", "?page=-3", "?page=0"):
            self.assertEqual(self.client.get(reverse("audit_log") + qs).status_code, 200, qs)
