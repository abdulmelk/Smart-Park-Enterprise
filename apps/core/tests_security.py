import pathlib
import re
import socket
import unittest
from datetime import timedelta
from decimal import Decimal

from django.contrib import admin
from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditLog
from apps.core.testing import make_facility, make_space, make_user, make_vehicle
from apps.currency.models import ExchangeRate
from apps.currency.services import set_rate
from apps.customers.models import Customer, Vehicle
from apps.parking.models import ParkingFacility, ParkingLevel, ParkingSpace, ParkingZone
from apps.parksessions import services as sess
from apps.parksessions.models import ParkingSession
from apps.payments import services as pay
from apps.payments.models import Invoice, Payment
from apps.pricing.models import PricingRule
from apps.reservations import services as resv
from apps.reservations.models import Reservation

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _redis_available(host="127.0.0.1", port=6379):
    """Fast TCP probe: a Redis cross-process test only runs where a server actually answers."""
    try:
        socket.create_connection((host, port), timeout=0.5).close()
        return True
    except OSError:
        return False


def snapshot():
    """Everything a forbidden / forged request must not be able to change."""
    return (list(ParkingSpace.objects.values_list("pk", "status", "is_active")),
            list(ParkingSession.objects.values_list("pk", "status", "exit_time", "calculated_fee")),
            list(Reservation.objects.values_list("pk", "status", "start_time", "end_time")),
            Payment.objects.count(), Invoice.objects.count(), PricingRule.objects.count(), ExchangeRate.objects.count(),
            User.objects.count(), Customer.objects.count(), Vehicle.objects.count(), ParkingFacility.objects.count(),
            AuditLog.objects.count())


class World(TestCase):
    def setUp(self):
        self.admin = make_user("Admin"); set_rate(self.admin, "13000")
        self.f, self.zone = make_facility()
        self.sp = [make_space(self.zone, str(i)) for i in range(1, 6)]
        self.v = [make_vehicle(plate=f"SEC{i}") for i in range(1, 5)]
        self.now = timezone.now()
        self.active = sess.register_entry(self.admin, self.v[0], self.sp[0], self.now - timedelta(minutes=70))
        self.pending = sess.register_entry(self.admin, self.v[1], self.sp[1], self.now - timedelta(minutes=80))
        sess.request_exit(self.admin, self.pending, self.now)
        self.res = resv.create_reservation(self.admin, self.v[2].customer, self.v[2], self.sp[2], self.now - timedelta(minutes=1),
                                           self.now + timedelta(hours=2), self.now)
        self.fmt = lambda t: timezone.localtime(t).strftime("%Y-%m-%dT%H:%M")

    def endpoints(self):
        """(name, url, payload, permission that is REQUIRED)"""
        res_payload = {"customer": self.v[3].customer.pk, "vehicle": self.v[3].pk, "parking_space": self.sp[3].pk,
                       "start_time": self.fmt(self.now + timedelta(hours=5)), "end_time": self.fmt(self.now + timedelta(hours=6))}
        return [
            ("entry", reverse("session_entry"), {"plate_number": "SEC4", "parking_space": self.sp[4].pk}, "register_entry"),
            ("exit", reverse("session_exit", args=[self.active.pk]), {}, "register_exit"),
            ("pay", reverse("session_pay", args=[self.pending.pk]), {"amount": str(self.pending.calculated_fee)}, "process_payment"),
            ("res_create", reverse("reservation_create"), res_payload, "manage_reservations"),
            ("res_edit", reverse("reservation_edit", args=[self.res.pk]), dict(res_payload, parking_space=self.sp[2].pk), "manage_reservations"),
            ("res_cancel", reverse("reservation_cancel", args=[self.res.pk]), {}, "manage_reservations"),
            ("res_convert", reverse("reservation_convert", args=[self.res.pk]), {}, "register_entry"),
            ("space_edit", reverse("space_edit", args=[self.sp[3].pk]), {"parking_zone": self.zone.pk, "space_number": "4", "space_type": "standard", "status": "maintenance", "is_active": "on"}, "manage_parking"),
            ("facility_create", reverse("facility_create"), {"name": "X", "code": "XX", "is_active": "on"}, "manage_parking"),
            ("pricing_create", reverse("pricing_create"), {"parking_facility": self.f.pk, "hourly_rate": "1", "daily_rate": "5", "grace_period_minutes": 5, "minimum_fee": "0", "is_active": "on"}, "manage_pricing"),
            ("customer_create", reverse("customer_create"), {"full_name": "Zed", "phone": "0770000001"}, "manage_customers"),
            ("user_create", reverse("user_create"), {"username": "hacker", "role": "Admin", "password": "Str0ng!Pass#77"}, "manage_users"),
            ("rate_update", reverse("currency"), {"rate": "99999"}, "manage_exchange_rate"),
        ]


class PermissionAndTamperTests(World):
    def test_every_write_endpoint_rejects_roles_without_permission_and_changes_nothing(self):
        for role in ("Admin", "Manager", "Operator", "Cashier"):
            user = make_user(role)
            for name, url, payload, perm in self.endpoints():
                if user.has_perm(f"core.{perm}"):
                    continue
                self.client.force_login(user)
                before = snapshot()
                r = self.client.post(url, payload)
                self.assertEqual(r.status_code, 403, f"{role} -> {name}")
                self.assertEqual(snapshot(), before, f"{role} changed state via {name}")

    def test_anonymous_cannot_write_anything(self):
        for name, url, payload, perm in self.endpoints():
            before = snapshot()
            r = self.client.post(url, payload)
            self.assertEqual(r.status_code, 302, name); self.assertIn("/login/", r["Location"])
            self.assertEqual(snapshot(), before, name)

    def test_csrf_enforced_on_every_write_endpoint(self):
        c = Client(enforce_csrf_checks=True); c.force_login(self.admin)
        for name, url, payload, perm in self.endpoints():
            before = snapshot()
            self.assertEqual(c.post(url, payload).status_code, 403, name)
            self.assertEqual(snapshot(), before, name)

    def test_get_requests_never_change_state(self):
        self.client.force_login(self.admin)
        urls = [u for _n, u, _p, _perm in self.endpoints() if "cancel" not in u and "convert" not in u]
        urls += [reverse(n) for n in ("dashboard", "parking_map", "sessions_active", "sessions_history", "payment_list",
                                      "invoice_list", "reservation_list", "reports_index", "audit_log", "user_list",
                                      "space_list", "pricing_list", "currency")]
        urls += [reverse("session_detail", args=[self.active.pk]), reverse("space_info", args=[self.sp[0].pk]),
                 reverse("report", args=["sessions"]), reverse("session_pay", args=[self.pending.pk])]
        before = snapshot()
        for u in urls:
            self.assertIn(self.client.get(u).status_code, (200, 405), u)
        self.assertEqual(snapshot(), before)

    def test_state_change_endpoints_are_post_only(self):
        self.client.force_login(self.admin)
        for name in ("reservation_cancel", "reservation_convert"):
            self.assertEqual(self.client.get(reverse(name, args=[self.res.pk])).status_code, 405)

    def test_forged_status_fields_are_ignored(self):
        """A manager must not free an occupied space or reopen a closed session by crafting form data."""
        self.client.force_login(make_user("Manager"))
        r = self.client.post(reverse("space_edit", args=[self.sp[0].pk]), {"parking_zone": self.zone.pk, "space_number": "1",
                             "space_type": "standard", "status": "available", "is_active": "on"})
        self.sp[0].refresh_from_db(); self.assertEqual(self.sp[0].status, "occupied")
        self.client.force_login(self.admin)
        closed = sess.register_entry(self.admin, make_vehicle(), self.sp[4], self.now)
        pay.pay_and_close(self.admin, closed, "0", now=self.now)
        r = self.client.post(reverse("session_pay", args=[closed.pk]), {"amount": "0", "status": "active"})
        closed.refresh_from_db(); self.assertEqual(closed.status, "closed"); self.assertEqual(Payment.objects.filter(parking_session=closed).count(), 1)

    def test_cashier_cannot_pay_a_session_that_has_not_exited(self):
        self.client.force_login(make_user("Cashier"))
        before = snapshot()
        self.client.post(reverse("session_pay", args=[self.active.pk]), {"amount": "20000"})
        self.assertEqual(snapshot(), before)


class ValidationRobustnessTests(World):
    def test_bad_input_never_causes_server_errors_or_state_change(self):
        self.client.force_login(self.admin)
        cases = [
            (reverse("currency"), {"rate": "9" * 25}), (reverse("currency"), {"rate": "-1"}), (reverse("currency"), {"rate": "abc"}),
            (reverse("pricing_create"), {"parking_facility": self.f.pk, "hourly_rate": "-5", "daily_rate": "1", "grace_period_minutes": 5, "minimum_fee": "0"}),
            (reverse("pricing_create"), {"parking_facility": 99999, "hourly_rate": "x"}),
            (reverse("session_entry"), {"plate_number": "SEC4", "parking_space": 999999}),
            (reverse("session_entry"), {"plate_number": "'; DROP TABLE x;--", "parking_space": self.sp[4].pk}),
            (reverse("session_pay", args=[self.pending.pk]), {"amount": "NaN"}), (reverse("session_pay", args=[self.pending.pk]), {"amount": "Infinity"}),
            (reverse("session_pay", args=[self.pending.pk]), {"amount": "1e400"}), (reverse("session_pay", args=[self.pending.pk]), {"amount": "-5"}),
            (reverse("reservation_create"), {"customer": "x", "vehicle": "y", "parking_space": "z", "start_time": "garbage", "end_time": "2026-99-99T99:99"}),
            (reverse("user_create"), {"username": "a" * 200, "role": "Nope", "password": "1"}),
            (reverse("user_create"), {"username": self.admin.username, "role": "Admin", "password": "Str0ng!Pass#77"}),
            (reverse("customer_create"), {"full_name": "<script>x</script>" * 50, "phone": "bad phone!"}),
        ]
        before = snapshot()
        for url, data in cases:
            r = self.client.post(url, data)
            self.assertLess(r.status_code, 500, (url, data)); self.assertIn(r.status_code, (200, 302, 400), (url, data))
        self.assertEqual((Payment.objects.count(), PricingRule.objects.count(), ExchangeRate.objects.count()), before[3:7][:1] + before[5:7] if False else (before[3], before[5], before[6]))
        self.assertEqual(ParkingSession.objects.count(), 2)

    def test_garbage_query_strings_do_not_crash(self):
        self.client.force_login(self.admin)
        for name in ("sessions_active", "sessions_history", "space_list", "reservation_list", "payment_list", "audit_log",
                     "customer_list", "vehicle_list", "invoice_list", "parking_map", "dashboard"):
            for qs in ("?q=%27%3B--", "?status=zzz&facility=abc&page=x", "?date=garbage&phase=zzz", "?period=custom&date_from=1&date_to=2"):
                self.assertLess(self.client.get(reverse(name) + qs).status_code, 500, (name, qs))


class ImmutabilityTests(World):
    def test_audit_payments_invoices_rates_cannot_be_bulk_changed_or_deleted(self):
        payment, invoice = pay.pay_and_close(self.admin, self.active, sess.preview_fee(self.active, self.now), now=self.now)
        for qs in (AuditLog.objects.all(), Payment.objects.all(), Invoice.objects.all(), ExchangeRate.objects.all()):
            with self.assertRaises(PermissionError): qs.delete()
            with self.assertRaises(PermissionError): qs.update(pk=1)
        with self.assertRaises(PermissionError): payment.delete()
        with self.assertRaises(PermissionError): invoice.delete()

    def test_admin_site_exposes_only_a_read_only_audit_log(self):
        registered = {m.__name__ for m in admin.site._registry}
        self.assertEqual(registered - {"User", "Group"}, {"AuditLog"})      # no business model is editable in /django-admin/
        ma = admin.site._registry[AuditLog]; req = type("R", (), {"user": User(is_superuser=True, is_active=True, is_staff=True)})()
        self.assertEqual((ma.has_add_permission(req), ma.has_change_permission(req), ma.has_delete_permission(req)), (False, False, False))
        self.client.force_login(make_user("Admin"))                       # not staff -> django-admin refuses
        self.assertEqual(self.client.get("/django-admin/").status_code, 302)

    def test_no_endpoint_edits_or_deletes_financial_records(self):
        pay.pay_and_close(self.admin, self.active, sess.preview_fee(self.active, self.now), now=self.now)
        inv = Invoice.objects.get(); self.client.force_login(self.admin)
        for url in (reverse("invoice_detail", args=[inv.pk]),):
            self.assertEqual(self.client.post(url, {"total_amount": "1"}).status_code, 405)
            self.assertEqual(self.client.delete(url).status_code, 405)
        inv.refresh_from_db(); self.assertNotEqual(inv.total_amount, Decimal("1"))
        from config.urls import urlpatterns  # noqa: F401
        names = [str(getattr(p, "name", "")) for p in __import__("django.urls", fromlist=["get_resolver"]).get_resolver().url_patterns]
        self.assertFalse([n for n in names if "delete" in n.lower()])

    def test_no_raw_sql_or_unsafe_orm_usage(self):
        pattern = re.compile(r"\.raw\(|\.extra\(|connection\.cursor|\bRawSQL\b|\.execute\(|mark_safe\(")
        offenders = []
        for path in (ROOT / "apps").rglob("*.py"):
            if "tests_" in path.name or "migrations" in str(path):
                continue
            for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if pattern.search(line):
                    offenders.append(f"{path.relative_to(ROOT)}:{i}")
        self.assertEqual(offenders, [])


class AuditCoverageTests(World):
    def test_every_administrative_mutation_is_audited(self):
        self.client.force_login(self.admin)
        lvl = {"parking_facility": self.f.pk, "name": "L9", "level_number": 9}
        zone = {"parking_level": ParkingLevel.objects.first().pk, "name": "Z9", "code": "Z9"}
        steps = [
            ("facility", reverse("facility_create"), {"name": "Aud", "code": "AUD", "is_active": "on"}),
            ("level", reverse("level_create"), lvl), ("zone", reverse("zone_create"), zone),
            ("space", reverse("space_create"), {"parking_zone": self.zone.pk, "space_number": "Q1", "space_type": "standard", "status": "available", "is_active": "on"}),
            ("space-status", reverse("space_edit", args=[self.sp[3].pk]), {"parking_zone": self.zone.pk, "space_number": "4", "space_type": "standard", "status": "maintenance", "is_active": "on"}),
            ("customer", reverse("customer_create"), {"full_name": "Audit Me", "phone": "0770000002"}),
            ("vehicle", reverse("vehicle_create"), {"customer": self.v[0].customer.pk, "plate_number": "AUD 1", "vehicle_type": "car"}),
            ("pricing", reverse("pricing_create"), {"parking_facility": self.f.pk, "hourly_rate": "5", "daily_rate": "50", "grace_period_minutes": 5, "minimum_fee": "0", "is_active": "on"}),
            ("user", reverse("user_create"), {"username": "audited", "role": "Cashier", "password": "Str0ng!Pass#77"}),
            ("rate", reverse("currency"), {"rate": "14000"}),
            ("reservation", reverse("reservation_create"), {"customer": self.v[3].customer.pk, "vehicle": self.v[3].pk, "parking_space": self.sp[4].pk,
                                                            "start_time": self.fmt(self.now + timedelta(hours=8)), "end_time": self.fmt(self.now + timedelta(hours=9))}),
        ]
        for label, url, data in steps:
            n = AuditLog.objects.count()
            r = self.client.post(url, data)
            self.assertEqual(r.status_code, 302, f"{label}: {getattr(r, 'context', None) and r.context['form'].errors}")
            self.assertGreater(AuditLog.objects.count(), n, f"{label} was not audited")
        u = User.objects.get(username="audited")
        for url, data in ((reverse("user_edit", args=[u.pk]), {"first_name": "A", "last_name": "B", "email": "", "role": "Operator", "is_active": "on"}),
                          (reverse("user_password", args=[u.pk]), {"password": "An0ther!Pass#88"})):
            n = AuditLog.objects.count(); self.client.post(url, data); self.assertGreater(AuditLog.objects.count(), n)
        for action in ("SPACE_STATUS", "PRICING", "RATE_UPDATE", "RES_CREATE", "ADMIN_EDIT"):
            self.assertTrue(AuditLog.objects.filter(action=action).exists(), action)

    def test_operational_actions_are_audited_with_the_acting_user(self):
        op = make_user("Operator"); self.client.force_login(op)
        self.client.post(reverse("session_entry"), {"plate_number": "SEC4", "parking_space": self.sp[4].pk})
        self.client.post(reverse("session_exit", args=[self.active.pk]))
        entry = AuditLog.objects.filter(action="ENTRY", user=op).first(); self.assertIsNotNone(entry)
        self.assertTrue(AuditLog.objects.filter(action="EXIT", user=op).exists())
        cashier = make_user("Cashier"); self.client.force_login(cashier)
        s = ParkingSession.objects.get(pk=self.pending.pk)
        self.client.post(reverse("session_pay", args=[s.pk]), {"amount": str(s.calculated_fee)})
        self.assertTrue(AuditLog.objects.filter(action="PAYMENT", user=cashier).exists())
        self.assertTrue(AuditLog.objects.filter(action="RES_CONVERT").count() == 0)
        self.client.force_login(op); self.client.post(reverse("reservation_convert", args=[self.res.pk]))
        self.assertTrue(AuditLog.objects.filter(action="RES_CONVERT", user=op).exists())


class StaffLoginThrottleTests(TestCase):
    """UI 5.1: /login/ (staff) is throttled per IP+username, same window semantics as the portal."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.user = make_user("Operator")

    def test_five_failed_attempts_block_even_the_correct_password(self):
        for _ in range(5):
            r = self.client.post(reverse("login"), {"username": self.user.username, "password": "bad"},
                                 REMOTE_ADDR="10.1.0.1")
            self.assertContains(r, "غير صحيحة")
        r = self.client.post(reverse("login"), {"username": self.user.username, "password": "Pass12345!x"},
                             REMOTE_ADDR="10.1.0.1")
        self.assertContains(r, "محاولات دخول كثيرة")            # correct password is still blocked in-window
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)   # and not signed in

    def test_block_is_scoped_to_ip_and_username_and_recovers(self):
        for _ in range(5):
            self.client.post(reverse("login"), {"username": self.user.username, "password": "bad"},
                             REMOTE_ADDR="10.1.0.2")
        ok = self.client.post(reverse("login"), {"username": self.user.username, "password": "Pass12345!x"},
                              REMOTE_ADDR="10.9.9.9")            # different IP: not blocked
        self.assertRedirects(ok, reverse("dashboard"))
        from django.core.cache import cache
        cache.clear()                                            # window passes: works again
        again = self.client.post(reverse("login"), {"username": self.user.username, "password": "Pass12345!x"},
                                 REMOTE_ADDR="10.1.0.2")
        self.assertRedirects(again, reverse("dashboard"))

    def test_successful_logins_under_the_limit_are_unaffected(self):
        r = self.client.post(reverse("login"), {"username": self.user.username, "password": "Pass12345!x"},
                             REMOTE_ADDR="10.3.0.1")
        self.assertRedirects(r, reverse("dashboard"))


class HttpsDeploymentTests(TestCase):
    """UI 5.1: the opt-in HTTPS settings work behind a reverse proxy (no redirect loops)."""

    @override_settings(SECURE_SSL_REDIRECT=True, SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"))
    def test_plain_http_is_upgraded_but_a_proxied_https_request_is_not(self):
        r = self.client.get(reverse("login"))                    # direct http: redirected to https
        self.assertEqual(r.status_code, 301)
        self.assertTrue(r["Location"].startswith("https://"), r["Location"])
        proxied = self.client.get(reverse("login"), HTTP_X_FORWARDED_PROTO="https")
        self.assertEqual(proxied.status_code, 200)               # the proxy-terminated request serves normally

    def test_csrf_trusted_origins_default_empty(self):
        from django.conf import settings
        self.assertEqual(settings.CSRF_TRUSTED_ORIGINS, [])      # opt-in via DJANGO_CSRF_TRUSTED_ORIGINS only

    def test_security_headers_and_cookie_flags(self):
        from django.conf import settings
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, "Lax")
        self.assertEqual(settings.CSRF_COOKIE_SAMESITE, "Lax")
        self.assertEqual(settings.X_FRAME_OPTIONS, "DENY")
        self.assertEqual(settings.SECURE_REFERRER_POLICY, "same-origin")
        # Secure cookies + nosniff switch on automatically with DEBUG=0 (already covered by the settings block)


class SeedDemoGuardTests(TestCase):
    """UI 5.1: demo accounts are never created in production mode unless --force is explicit."""

    def test_refused_when_debug_is_off(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError
        from django.test import override_settings
        from django.contrib.auth.models import User
        with override_settings(DEBUG=False):
            with self.assertRaises(CommandError):
                call_command("seed_demo")
        self.assertFalse(User.objects.filter(username="admin").exists())   # nothing was created

    def test_runs_normally_in_debug_mode(self):
        from django.core.management import call_command
        from django.test import override_settings
        from django.contrib.auth.models import User
        with override_settings(DEBUG=True):                    # the runner forces DEBUG=False during tests
            call_command("seed_demo")
        self.assertTrue(User.objects.filter(username="admin").exists())

    def test_force_runs_even_with_debug_off(self):
        from django.core.management import call_command
        from django.test import override_settings
        from django.contrib.auth.models import User
        with override_settings(DEBUG=False):
            call_command("seed_demo", force=True)                  # explicit escape hatch, disposable envs only
        self.assertTrue(User.objects.filter(username="admin").exists())


class LoggingAndErrorHandlingTests(TestCase):
    """UI 5.2: security events are logged with scalars only, admins get error emails, 500 stays generic."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.user = make_user("Operator")

    def test_staff_throttle_logs_ip_and_user_but_never_the_password(self):
        marker = "XyZ#never-log-me"
        with self.assertLogs("apps.core.views", level="WARNING") as cm:
            for _ in range(6):                                   # 5 failures + the throttled 6th attempt
                self.client.post(reverse("login"), {"username": self.user.username, "password": marker},
                                 REMOTE_ADDR="10.5.0.1")
        blob = "\n".join(cm.output)
        self.assertIn("staff login throttled", blob)
        self.assertIn("10.5.0.1", blob)
        self.assertIn(self.user.username, blob)
        self.assertNotIn(marker, blob)                           # attempted passwords must never reach the log

    def test_portal_throttle_events_are_logged_without_passwords(self):
        make_user("Customer", username="custT")
        marker = "portal-bad-pass"
        with self.assertLogs("apps.portal.views", level="WARNING") as cm:
            for _ in range(6):
                self.client.post(reverse("portal_login"), {"username": "custT", "password": marker},
                                 REMOTE_ADDR="10.7.0.1")
        blob = "\n".join(cm.output)
        self.assertIn("portal login throttled", blob)
        self.assertNotIn(marker, blob)

    def test_seed_refusal_is_logged(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError
        with override_settings(DEBUG=False), self.assertLogs("apps.core.management.commands.seed_demo", "WARNING") as cm:
            with self.assertRaises(CommandError):
                call_command("seed_demo")
        self.assertIn("refused", "\n".join(cm.output))

    def test_error_500_handler_renders_generic_friendly_page(self):
        from django.test import RequestFactory
        from apps.core.views import error_500
        r = error_500(RequestFactory().get("/anything"))
        self.assertEqual(r.status_code, 500)
        body = r.content.decode()
        self.assertIn("حدث خطأ غير متوقع", body)
        self.assertNotIn("Traceback", body)
        self.assertNotIn("exception", body.lower())              # no technical detail reaches the user

    def test_error_500_page_is_wired_in_the_urlconf(self):
        from django.urls import get_resolver
        self.assertEqual(get_resolver().resolve_error_handler(500).__name__, "error_500")

    def test_admins_receive_error_emails_without_secrets(self):
        from django.core import mail
        with override_settings(ADMINS=[("Ops", "ops@example.com")],
                               EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                               SERVER_EMAIL="root@localhost"):
            try:
                raise RuntimeError("ui52-boom-marker")
            except RuntimeError:
                import logging
                logging.getLogger("django.request").error("unhandled", exc_info=True)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["ops@example.com"])
        self.assertIn("ui52-boom-marker", mail.outbox[0].body)   # the exception reaches the admins…
        self.assertNotIn("dev-only-insecure-key", mail.outbox[0].body)   # …without the secret key or settings dumps


class SharedCacheAcrossProcessesTests(TestCase):
    """UI 5.3: the default cache is shared between real OS processes, so rate limits hold for
    every Gunicorn worker (LocMemCache — the old implicit default — was per-process)."""

    def _probe(self, cache_dir, code):
        """Run `code` in a fresh Python/Django process pointed at the same cache directory."""
        import os
        import subprocess
        import sys
        env = dict(os.environ, PYTHONUTF8="1", DJANGO_CACHE_LOCATION=cache_dir)
        r = subprocess.run([sys.executable, str(ROOT / "manage.py"), "shell", "-c", code],
                           capture_output=True, text=True, env=env, timeout=180, cwd=str(ROOT))
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        return r.stdout

    def test_values_and_throttle_counters_cross_the_process_boundary(self):
        import tempfile
        from django.core.cache import cache
        from apps.portal import services
        with tempfile.TemporaryDirectory() as d:
            with override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
                                                       "LOCATION": d, "TIMEOUT": 600}}):
                cache.set("ui53-probe", "cross-process-value", 600)
                out = self._probe(d, "from django.core.cache import cache; print(cache.get('ui53-probe'))")
                self.assertIn("cross-process-value", out)            # a second process sees the stored value

                for _ in range(5):                                   # parent consumes the whole window
                    self.assertTrue(services.throttle("ui53-rl", limit=5, period=600))
                out = self._probe(d, "from apps.portal.services import throttled; "
                                     "print('blocked' if throttled('ui53-rl', limit=5) else 'open')")
                self.assertIn("blocked", out)                        # the limit still holds across processes

    def test_default_cache_is_the_shared_filebased_backend(self):
        from django.conf import settings
        self.assertEqual(settings.CACHES["default"]["BACKEND"],
                         "django.core.cache.backends.filebased.FileBasedCache")

    def test_default_logging_keeps_file_and_console(self):
        from django.conf import settings
        self.assertEqual(set(settings.LOGGING["root"]["handlers"]), {"console", "file"})


class RedisCacheOptionTests(TestCase):
    """UI 5.3 (approved deps): DJANGO_REDIS_URL switches the shared cache to Redis, and the
    system check refuses a deployment whose Redis server cannot be reached."""

    def _probe(self, code, extra_env=None):
        import os
        import subprocess
        import sys
        env = dict(os.environ, PYTHONUTF8="1")
        env.update(extra_env or {})
        r = subprocess.run([sys.executable, str(ROOT / "manage.py"), "shell", "-c", code],
                           capture_output=True, text=True, env=env, timeout=180, cwd=str(ROOT))
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        return r.stdout

    def test_django_redis_url_selects_the_redis_backend(self):
        out = self._probe("from django.conf import settings; print(settings.CACHES['default']['BACKEND'])",
                          {"DJANGO_REDIS_URL": "redis://127.0.0.1:6379/1"})   # import-time only: no server needed
        self.assertIn("django_redis.cache.RedisCache", out)
        self.assertIn("smartpark", self._probe("from django.conf import settings; print(settings.CACHES['default']['KEY_PREFIX'])",
                                               {"DJANGO_REDIS_URL": "redis://127.0.0.1:6379/1"}))

    def test_unreachable_redis_fails_the_system_check(self):
        import os
        import subprocess
        import sys
        env = dict(os.environ, DJANGO_REDIS_URL="redis://127.0.0.1:6399/9")   # nothing listens here
        r = subprocess.run([sys.executable, str(ROOT / "manage.py"), "check"],
                           capture_output=True, text=True, env=env, timeout=180, cwd=str(ROOT))
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("smartpark.E001", r.stdout + r.stderr)   # adoption is blocked until the server answers

    @unittest.skipUnless(_redis_available(), "no local Redis server on 127.0.0.1:6379")
    def test_redis_counters_are_shared_between_processes(self):
        from django.core.cache import cache
        from apps.portal import services
        cfg = {"BACKEND": "django_redis.cache.RedisCache", "LOCATION": "redis://127.0.0.1:6379/1",
               "KEY_PREFIX": "ui53test", "TIMEOUT": 600, "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"}}
        with override_settings(CACHES={"default": cfg}):
            for _ in range(5):
                self.assertTrue(services.throttle("ui53-redis-rl", limit=5, period=600))
        out = self._probe("from apps.portal.services import throttled; "
                          "print('blocked' if throttled('ui53-redis-rl', limit=5) else 'open')",
                          {"DJANGO_REDIS_URL": "redis://127.0.0.1:6379/1"})
        self.assertIn("blocked", out)                            # INCR is atomic: the limit holds exactly
