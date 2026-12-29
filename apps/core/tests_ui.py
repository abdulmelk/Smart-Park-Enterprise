from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.testing import make_facility, make_space, make_user, make_vehicle
from apps.parksessions import services as sess
from apps.parksessions.models import ParkingSession
from apps.payments.models import Invoice, Payment


class AuthAndPermissionTests(TestCase):
    def setUp(self):
        self.users = {r: make_user(r) for r in ("Admin", "Manager", "Operator", "Cashier")}

    def get(self, role, name, *args):
        self.client.force_login(self.users[role])
        return self.client.get(reverse(name, args=args))

    def test_anonymous_redirected_to_login(self):
        for name in ("dashboard", "facility_list", "pricing_list", "sessions_active", "payment_list", "audit_log",
                     "reports_index", "user_list", "customer_list", "reservation_list"):
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 302, name)
            self.assertIn("/login/", r["Location"])

    def test_role_matrix(self):
        matrix = {   # url name -> roles allowed (200)
            "dashboard": {"Admin", "Manager", "Operator", "Cashier"},
            "facility_list": {"Admin", "Manager"},
            "level_list": {"Admin", "Manager"}, "zone_list": {"Admin", "Manager"},
            "space_list": {"Admin", "Manager", "Operator"},
            "customer_list": {"Admin", "Manager", "Operator"}, "vehicle_list": {"Admin", "Manager", "Operator"},
            "customer_create": {"Admin", "Manager"},
            "pricing_list": {"Admin", "Manager"},
            "session_entry": {"Admin", "Operator"},
            "sessions_active": {"Admin", "Manager", "Operator", "Cashier"},
            "sessions_history": {"Admin", "Manager", "Operator", "Cashier"},
            "payment_list": {"Admin", "Cashier"},
            "invoice_list": {"Admin", "Manager", "Cashier"},
            "reservation_list": {"Admin", "Manager"},
            "reports_index": {"Admin", "Manager"},
            "audit_log": {"Admin"}, "user_list": {"Admin"}, "user_create": {"Admin"},
        }
        for name, allowed in matrix.items():
            for role in self.users:
                code = self.get(role, name).status_code
                self.assertEqual(code, 200 if role in allowed else 403, f"{name} as {role}: {code}")

    def test_forbidden_page_is_arabic_403(self):
        r = self.get("Cashier", "pricing_list")
        self.assertContains(r, "غير مصرح", status_code=403)

    def test_login_logout(self):
        r = self.client.post(reverse("login"), {"username": self.users["Admin"].username, "password": "Pass12345!x"})
        self.assertRedirects(r, reverse("dashboard"))
        self.client.post(reverse("logout"))
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)

    def test_bad_login(self):
        r = self.client.post(reverse("login"), {"username": "x", "password": "y"})
        self.assertContains(r, "غير صحيحة")


class WorkflowViewTests(TestCase):
    def setUp(self):
        self.operator, self.cashier, self.admin = make_user("Operator"), make_user("Cashier"), make_user("Admin")
        self.facility, self.zone = make_facility()
        self.space = make_space(self.zone, "1")
        self.vehicle = make_vehicle(plate="ABC 123")

    def test_entry_exit_pay_via_ui(self):
        self.client.force_login(self.operator)
        r = self.client.post(reverse("session_entry"), {"plate_number": "abc-123", "parking_space": self.space.pk})
        s = ParkingSession.objects.get()
        self.assertRedirects(r, reverse("session_detail", args=[s.pk]))
        s.entry_time = timezone.now() - timedelta(minutes=70); s.save(update_fields=["entry_time"])

        self.client.post(reverse("session_exit", args=[s.pk]))
        s.refresh_from_db()
        self.assertEqual((s.status, s.calculated_fee), ("pending_payment", Decimal("20000.00")))

        self.client.force_login(self.cashier)
        bad = self.client.post(reverse("session_pay", args=[s.pk]), {"amount": "5"})
        self.assertContains(bad, "المبلغ غير صحيح")
        ok = self.client.post(reverse("session_pay", args=[s.pk]), {"amount": "20000"})
        inv = Invoice.objects.get()
        self.assertRedirects(ok, reverse("invoice_detail", args=[inv.pk]))
        self.assertContains(self.client.get(ok["Location"]), inv.invoice_number)
        s.refresh_from_db()
        self.assertEqual(s.status, "closed")

    def test_unknown_plate_rejected(self):
        self.client.force_login(self.operator)
        r = self.client.post(reverse("session_entry"), {"plate_number": "NOPE", "parking_space": self.space.pk})
        self.assertContains(r, "غير مسجلة")

    def test_operator_cannot_pay_and_cashier_cannot_enter(self):
        s = sess.register_entry(self.admin, self.vehicle, self.space)
        sess.request_exit(self.admin, s)
        self.client.force_login(self.operator)
        self.assertEqual(self.client.post(reverse("session_pay", args=[s.pk]), {"amount": "0"}).status_code, 403)
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.post(reverse("session_entry"), {}).status_code, 403)
        self.assertEqual(self.client.post(reverse("session_exit", args=[s.pk])).status_code, 403)

    def test_get_does_not_mutate(self):
        s = sess.register_entry(self.admin, self.vehicle, self.space)
        self.client.force_login(self.admin)
        self.client.get(reverse("session_exit", args=[s.pk]))
        s.refresh_from_db()
        self.assertEqual(s.status, "active")

    def test_csrf_enforced(self):
        from django.test import Client
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.operator)
        self.assertEqual(c.post(reverse("session_entry"), {}).status_code, 403)

    def test_dashboard_reports_and_audit_render(self):
        s = sess.register_entry(self.admin, self.vehicle, self.space)
        self.client.force_login(self.admin)
        for name in ("dashboard", "audit_log", "reports_index", "invoice_list", "payment_list"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        for slug in ("daily-revenue", "monthly-revenue", "sessions", "current-vehicles", "occupancy", "payments",
                     "reservations"):
            self.assertEqual(self.client.get(reverse("report", args=[slug])).status_code, 200, slug)
        r = self.client.get(reverse("report", args=["sessions"]) + "?export=csv")
        self.assertEqual(r["Content-Type"], "text/csv; charset=utf-8")
        self.assertEqual(self.client.get("/reports/unknown/").status_code, 404)


class AdminCrudViewTests(TestCase):
    def setUp(self):
        self.admin = make_user("Admin")
        self.client.force_login(self.admin)
        self.facility, self.zone = make_facility()

    def test_create_pricing_rule_replaces_active(self):
        from apps.pricing.models import PricingRule
        r = self.client.post(reverse("pricing_create"), {
            "parking_facility": self.facility.pk, "hourly_rate": "12000", "daily_rate": "90000",
            "grace_period_minutes": 10, "minimum_fee": "12000", "is_active": "on"})
        self.assertRedirects(r, reverse("pricing_list"))
        self.assertEqual(PricingRule.objects.filter(parking_facility=self.facility, is_active=True).count(), 1)
        self.assertEqual(PricingRule.objects.get(is_active=True).hourly_rate, Decimal("12000.00"))

    def test_duplicate_plate_and_normalization(self):
        from apps.customers.models import Customer
        c = Customer.objects.create(full_name="x", phone="0770000")
        self.client.post(reverse("vehicle_create"), {"customer": c.pk, "plate_number": "ab 12-3", "vehicle_type": "car"})
        r = self.client.post(reverse("vehicle_create"), {"customer": c.pk, "plate_number": "AB123", "vehicle_type": "car"})
        self.assertContains(r, "مسجل مسبقًا")

    def test_space_create_and_user_management(self):
        r = self.client.post(reverse("space_create"), {"parking_zone": self.zone.pk, "space_number": "z9",
                                                       "space_type": "standard", "status": "available", "is_active": "on"})
        self.assertRedirects(r, reverse("space_list"))
        r = self.client.post(reverse("user_create"), {"username": "newop", "first_name": "a", "last_name": "b",
                                                      "email": "", "role": "Operator", "password": "Str0ng!Pass#9"})
        self.assertRedirects(r, reverse("user_list"))
        from django.contrib.auth.models import User
        self.assertTrue(User.objects.get(username="newop").has_perm("core.register_entry"))

    def test_weak_password_rejected(self):
        r = self.client.post(reverse("user_create"), {"username": "weak", "role": "Cashier", "password": "123"})
        self.assertEqual(r.status_code, 200)
        from django.contrib.auth.models import User
        self.assertFalse(User.objects.filter(username="weak").exists())

    def test_reservation_ui_and_cancel(self):
        from apps.reservations.models import Reservation
        v = make_vehicle(); sp = make_space(self.zone, "R1")
        start = (timezone.localtime() + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
        end = (timezone.localtime() + timedelta(hours=4)).strftime("%Y-%m-%dT%H:%M")
        data = {"customer": v.customer.pk, "vehicle": v.pk, "parking_space": sp.pk, "start_time": start, "end_time": end}
        self.assertRedirects(self.client.post(reverse("reservation_create"), data), reverse("reservation_list"))
        dup = self.client.post(reverse("reservation_create"), data)
        self.assertContains(dup, "متداخل")
        res = Reservation.objects.get()
        self.assertEqual(self.client.get(reverse("reservation_cancel", args=[res.pk])).status_code, 405)
        self.client.post(reverse("reservation_cancel", args=[res.pk]))
        res.refresh_from_db()
        self.assertEqual(res.status, "cancelled")


class SpaceStatusUITests(TestCase):
    def test_space_maintenance_roundtrip_and_occupied_locked(self):
        from apps.core.models import AuditLog
        from apps.parking.models import ParkingSpace
        admin = make_user("Admin"); self.client.force_login(admin)
        f, zone = make_facility(); sp = make_space(zone, "E1")
        base = {"parking_zone": zone.pk, "space_number": "E1", "space_type": "standard", "is_active": "on"}
        self.client.post(reverse("space_edit", args=[sp.pk]), dict(base, status="maintenance"))
        sp.refresh_from_db(); self.assertEqual(sp.status, "maintenance")
        self.assertTrue(AuditLog.objects.filter(action="SPACE_STATUS", entity_type="ParkingSpace").exists())
        self.client.post(reverse("space_edit", args=[sp.pk]), dict(base, status="available"))
        sp.refresh_from_db(); self.assertEqual(sp.status, "available")
        sess.register_entry(admin, make_vehicle(), sp)
        self.client.post(reverse("space_edit", args=[sp.pk]), dict(base, status="maintenance"))
        sp.refresh_from_db(); self.assertEqual(sp.status, "occupied")   # tampering ignored (field disabled)

    def test_operator_session_detail_hides_invoice_link(self):
        admin, op = make_user("Admin"), make_user("Operator")
        f, zone = make_facility(); sp = make_space(zone, "E2"); v = make_vehicle()
        s = sess.register_entry(admin, v, sp)
        from apps.payments import services as pay
        pay.pay_and_close(admin, s, "0")
        self.client.force_login(op)
        r = self.client.get(reverse("session_detail", args=[s.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "/payments/invoices/")


class XssAndSecretsTests(TestCase):
    def test_user_input_is_escaped_in_lists_and_detail(self):
        from apps.customers.models import Customer
        admin = make_user("Admin"); self.client.force_login(admin)
        c = Customer.objects.create(full_name="<script>alert(1)</script>", phone="0770000")
        for url in (reverse("customer_list"), reverse("customer_detail", args=[c.pk])):
            body = self.client.get(url).content.decode()
            self.assertNotIn("<script>alert(1)</script>", body)
            self.assertIn("&lt;script&gt;", body)


class CustomerDetailSectionsTests(TestCase):
    """Read-only history sections on the customer page, each gated by its own permission."""

    def setUp(self):
        from apps.payments import services as pay
        from apps.reservations import services as resv
        self.facility, self.zone = make_facility()
        sp1, sp2 = make_space(self.zone, "C1"), make_space(self.zone, "C2")
        self.vehicle = make_vehicle()
        self.customer = self.vehicle.customer
        self.admin = make_user("Admin")
        now = timezone.now()
        s = sess.register_entry(self.admin, self.vehicle, sp1, now - timedelta(minutes=90))
        pay.pay_and_close(self.admin, s, sess.preview_fee(s, now - timedelta(minutes=30)),
                          now=now - timedelta(minutes=30))
        resv.create_reservation(self.admin, self.customer, make_vehicle(customer=self.customer), sp2,
                                now + timedelta(hours=2), now + timedelta(hours=4), now)

    def test_admin_sees_all_history_sections(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("customer_detail", args=[self.customer.pk]))
        self.assertContains(r, "آخر جلسات الوقوف")
        self.assertContains(r, "آخر الحجوزات")
        self.assertContains(r, "آخر الفواتير")

    def test_operator_sees_sessions_but_not_reservations_or_invoices(self):
        self.client.force_login(make_user("Operator"))
        r = self.client.get(reverse("customer_detail", args=[self.customer.pk]))
        self.assertContains(r, "آخر جلسات الوقوف")
        self.assertNotContains(r, "آخر الحجوزات")
        self.assertNotContains(r, "آخر الفواتير")


class CustomerUserLinkTests(TestCase):
    """UI 3.1: optional OneToOne link between a Customer and a portal User account (nullable, unique, SET_NULL)."""

    def test_customer_without_user_is_valid(self):
        c = make_vehicle().customer
        c.refresh_from_db()
        self.assertIsNone(c.user)          # NULL keeps existing records untouched

    def test_link_roundtrip_both_directions(self):
        from django.contrib.auth.models import User
        u = User.objects.create_user("portal1")
        c = make_vehicle().customer
        c.user = u
        c.save()
        c.refresh_from_db()
        self.assertEqual(c.user, u)
        self.assertEqual(u.customer, c)    # related_name

    def test_link_must_be_unique(self):
        from django.contrib.auth.models import User
        from django.db import IntegrityError
        u = User.objects.create_user("portal2")
        first = make_vehicle().customer
        first.user = u
        first.save()
        second = make_vehicle().customer
        second.user = u
        with self.assertRaises(IntegrityError):
            second.save()

    def test_deleting_user_preserves_customer(self):
        from django.contrib.auth.models import User
        u = User.objects.create_user("portal3")
        c = make_vehicle().customer
        c.user = u
        c.save()
        uid = u.pk
        u.delete()
        c.refresh_from_db()
        self.assertIsNone(c.user)          # SET_NULL: the customer record survives
        self.assertFalse(User.objects.filter(pk=uid).exists())


class CustomerAccessTests(TestCase):
    """UI 3.2: a Customer account has no staff permissions and is denied every admin path."""

    ADMIN_PATHS = ("dashboard", "facility_list", "level_list", "zone_list", "space_list", "parking_map",
                   "customer_list", "customer_create", "vehicle_list", "pricing_list", "sessions_active",
                   "sessions_history", "session_entry", "payment_list", "invoice_list", "reservation_list",
                   "reservation_create", "reports_index", "audit_log", "user_list", "user_create")

    def setUp(self):
        self.customer = make_user("Customer")

    def test_customer_denied_every_admin_path(self):
        self.client.force_login(self.customer)
        for name in self.ADMIN_PATHS:
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 403, f"{name}: expected 403, got {r.status_code}")

    def test_staff_roles_keep_access(self):
        for role, name in (("Admin", "dashboard"), ("Manager", "reports_index"),
                           ("Operator", "sessions_active"), ("Cashier", "payment_list")):
            self.client.force_login(make_user(role))
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, f"{role} -> {name}")
