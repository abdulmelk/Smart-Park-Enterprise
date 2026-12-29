from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditLog
from apps.core.testing import make_facility, make_space, make_user, make_vehicle
from apps.parking.models import ParkingSpace
from apps.parksessions import services as sess
from apps.parksessions.models import ParkingSession
from apps.pricing.services import compute_breakdown
from apps.reservations import services as resv

T0 = timezone.now()


def bd(minutes, **kw):
    a = dict(hourly_rate="10000", daily_rate="100000", grace_period_minutes=15, minimum_fee="0"); a.update(kw)
    return compute_breakdown(T0, T0 + timedelta(minutes=minutes), **a)


class BreakdownTests(TestCase):
    def test_grace(self):
        b = bd(10); self.assertTrue(b["within_grace"]); self.assertEqual(b["fee"], Decimal("0.00"))

    def test_hours_and_cap_and_days(self):
        b = bd(70); self.assertEqual((b["remainder_hours"], b["fee"], b["capped"]), (2, Decimal("20000.00"), False))
        b = bd(12 * 60); self.assertTrue(b["capped"]); self.assertEqual(b["fee"], Decimal("100000.00"))
        b = bd(25 * 60); self.assertEqual((b["full_days"], b["remainder_hours"], b["fee"]), (1, 1, Decimal("110000.00")))

    def test_minimum_fee_step(self):
        b = bd(20, minimum_fee="15000"); self.assertTrue(b["minimum_applied"]); self.assertEqual(b["fee"], Decimal("15000.00"))
        self.assertFalse(bd(100, minimum_fee="15000")["minimum_applied"])

    def test_breakdown_fee_equals_calculate_fee(self):
        from apps.pricing.services import calculate_fee
        for m in (1, 15, 16, 60, 61, 600, 1440, 1441, 3000):
            self.assertEqual(bd(m)["fee"], calculate_fee(T0, T0 + timedelta(minutes=m), 10000, 100000, 15, 0))


class EntryFlowTests(TestCase):
    def setUp(self):
        self.operator, self.admin = make_user("Operator"), make_user("Admin")
        self.f, self.zone = make_facility()
        self.sp = [make_space(self.zone, str(i)) for i in range(1, 5)]
        self.v = make_vehicle(plate="ABC 123")
        self.client.force_login(self.operator)

    def test_lookup_shows_customer_and_available_spaces(self):
        r = self.client.get(reverse("session_entry"), {"plate": "abc-123"})
        self.assertContains(r, self.v.customer.full_name); self.assertContains(r, "ABC123")
        self.assertEqual(r.content.decode().count('name="parking_space"'), 4)
        self.assertContains(self.client.get(reverse("session_entry"), {"plate": "NOPE"}), "غير مسجلة")
        self.assertNotContains(self.client.get(reverse("session_entry"), {"plate": "NOPE"}), 'name="parking_space"')

    def test_preselected_space_and_facility_filter(self):
        r = self.client.get(reverse("session_entry"), {"plate": "ABC123", "space": self.sp[2].pk})
        self.assertRegex(r.content.decode(), rf'value="{self.sp[2].pk}"[^>]*checked')
        f2, z2 = make_facility(); other = make_space(z2, "9")
        r = self.client.get(reverse("session_entry"), {"plate": "ABC123", "facility": f2.pk})
        self.assertEqual(r.content.decode().count('name="parking_space"'), 1)

    def test_post_success_redirects_to_detail_and_audits(self):
        r = self.client.post(reverse("session_entry"), {"plate_number": "ABC123", "parking_space": self.sp[0].pk}, follow=True)
        s = ParkingSession.objects.get()
        self.assertEqual(r.redirect_chain[-1][0], reverse("session_detail", args=[s.pk]))
        self.assertContains(r, "تم تسجيل دخول")
        self.sp[0].refresh_from_db(); self.assertEqual(self.sp[0].status, "occupied")
        self.assertTrue(AuditLog.objects.filter(action="ENTRY").exists())

    def test_open_session_blocks_second_entry_in_ui_and_post(self):
        sess.register_entry(self.admin, self.v, self.sp[0])
        r = self.client.get(reverse("session_entry"), {"plate": "ABC123"})
        self.assertContains(r, "جلسة مفتوحة"); self.assertNotContains(r, 'name="parking_space"')
        r = self.client.post(reverse("session_entry"), {"plate_number": "ABC123", "parking_space": self.sp[1].pk})
        self.assertEqual(r.status_code, 200); self.assertEqual(ParkingSession.objects.count(), 1)

    def test_double_submit_creates_one_session(self):
        data = {"plate_number": "ABC123", "parking_space": self.sp[0].pk}
        self.client.post(reverse("session_entry"), data); self.client.post(reverse("session_entry"), data)
        self.assertEqual(ParkingSession.objects.count(), 1)

    def test_reserved_space_selectable_only_by_owner(self):
        now = timezone.now(); other = make_vehicle()
        resv.create_reservation(self.admin, other.customer, other, self.sp[1], now - timedelta(minutes=1), now + timedelta(hours=1), now)
        r = self.client.get(reverse("session_entry"), {"plate": "ABC123"})
        self.assertRegex(r.content.decode(), rf'value="{self.sp[1].pk}"[^>]*disabled')
        r = self.client.post(reverse("session_entry"), {"plate_number": "ABC123", "parking_space": self.sp[1].pk})
        self.assertContains(r, "محجوز"); self.assertEqual(ParkingSession.objects.count(), 0)
        r = self.client.get(reverse("session_entry"), {"plate": other.plate_number})
        self.assertNotRegex(r.content.decode(), rf'value="{self.sp[1].pk}"[^>]*disabled')

    def test_cashier_cannot_enter(self):
        self.client.force_login(make_user("Cashier"))
        self.assertEqual(self.client.get(reverse("session_entry")).status_code, 403)
        self.assertEqual(self.client.post(reverse("session_entry"), {}).status_code, 403)

    def test_entry_rolls_back_when_audit_fails(self):
        with mock.patch("apps.parksessions.services.audit", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                sess.register_entry(self.admin, self.v, self.sp[0])
        self.sp[0].refresh_from_db()
        self.assertEqual((ParkingSession.objects.count(), self.sp[0].status), (0, "available"))


class SessionListAndExitTests(TestCase):
    def setUp(self):
        self.admin = make_user("Admin"); self.client.force_login(self.admin)
        self.f1, z1 = make_facility(); self.f2, z2 = make_facility()
        self.v1, self.v2 = make_vehicle(plate="AAA111"), make_vehicle(plate="BBB222")
        now = timezone.now()
        self.s1 = sess.register_entry(self.admin, self.v1, make_space(z1, "1"), now - timedelta(minutes=95))
        self.s2 = sess.register_entry(self.admin, self.v2, make_space(z2, "1"), now - timedelta(minutes=30))

    def test_search_filters_and_columns(self):
        r = self.client.get(reverse("sessions_active"), {"q": "aaa"})
        self.assertContains(r, "AAA111"); self.assertNotContains(r, "BBB222")
        r = self.client.get(reverse("sessions_active"), {"q": self.v2.customer.full_name})
        self.assertContains(r, "BBB222"); self.assertNotContains(r, "AAA111")
        r = self.client.get(reverse("sessions_active"), {"facility": self.f1.pk})
        self.assertContains(r, "AAA111"); self.assertNotContains(r, "BBB222")
        r = self.client.get(reverse("sessions_active"))
        self.assertContains(r, "1 س 35 د"); self.assertContains(r, "20,000"); self.assertContains(r, reverse("session_detail", args=[self.s1.pk]))

    def test_exit_page_shows_pricing_details_without_mutation(self):
        r = self.client.get(reverse("session_exit", args=[self.s1.pk]))
        self.assertContains(r, "تفاصيل التسعير"); self.assertContains(r, "الرسوم المستحقة"); self.assertContains(r, "1 س 35 د")
        self.s1.refresh_from_db(); self.assertEqual(self.s1.status, "active")

    def test_exit_then_pay_page_uses_frozen_breakdown(self):
        self.client.post(reverse("session_exit", args=[self.s1.pk]))
        self.s1.refresh_from_db(); self.assertEqual(self.s1.status, "pending_payment")
        r = self.client.get(reverse("session_pay", args=[self.s1.pk]))
        self.assertContains(r, "تفاصيل التسعير")
        self.assertContains(r, f"{self.s1.calculated_fee:,.0f}")
        r = self.client.post(reverse("session_pay", args=[self.s1.pk]), {"amount": str(self.s1.calculated_fee)})
        self.s1.refresh_from_db(); self.assertEqual(self.s1.status, "closed")
        self.assertEqual(ParkingSpace.objects.get(pk=self.s1.parking_space_id).status, "available")

    def test_session_detail_has_breakdown(self):
        self.assertContains(self.client.get(reverse("session_detail", args=[self.s2.pk])), "تفاصيل التسعير")
