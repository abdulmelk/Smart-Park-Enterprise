from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditLog
from apps.core.testing import make_facility, make_space, make_user, make_vehicle
from apps.currency.models import ExchangeRate
from apps.currency.services import get_current_rate, set_rate, syp_to_usd, usd_to_syp
from apps.parksessions import services as sess
from apps.payments import services as pay


class RateServiceTests(TestCase):
    def setUp(self):
        self.admin = make_user("Admin")

    def test_conversion_math_and_rounding(self):
        r = set_rate(self.admin, "13000")
        self.assertEqual(syp_to_usd(Decimal("26000"), r), Decimal("2.00"))
        self.assertEqual(syp_to_usd(Decimal("10000"), r), Decimal("0.77"))
        self.assertEqual(usd_to_syp(Decimal("2.5"), r), Decimal("32500.00"))

    def test_no_rate_returns_none(self):
        self.assertIsNone(syp_to_usd(Decimal("1000")))
        self.assertIsNone(get_current_rate())

    def test_latest_rate_wins_and_history_kept(self):
        set_rate(self.admin, "13000"); set_rate(self.admin, "14000")
        self.assertEqual(get_current_rate().rate, Decimal("14000.0000"))
        self.assertEqual(ExchangeRate.objects.count(), 2)
        self.assertEqual(AuditLog.objects.filter(action="RATE_UPDATE").count(), 2)

    def test_invalid_rates_rejected(self):
        for bad in ("0", "-5", "abc"):
            with self.assertRaises(ValidationError):
                set_rate(self.admin, bad)

    def test_rates_immutable_and_undeletable(self):
        r = set_rate(self.admin, "13000")
        r.rate = Decimal("1"); 
        with self.assertRaises(PermissionError): r.save()
        with self.assertRaises(PermissionError): r.delete()
        with self.assertRaises(PermissionError): ExchangeRate.objects.all().delete()


class PaymentSnapshotTests(TestCase):
    def test_payment_and_invoice_keep_rate_used_at_payment_time(self):
        admin = make_user("Admin"); set_rate(admin, "13000")
        f, zone = make_facility(); sp = make_space(zone, "1"); v = make_vehicle()
        now = timezone.now()
        s = sess.register_entry(admin, v, sp, now)
        payment, invoice = pay.pay_and_close(admin, s, "30000", now=now + timedelta(minutes=130))
        self.assertEqual((payment.exchange_rate, payment.amount_usd), (Decimal("13000.0000"), Decimal("2.31")))
        set_rate(admin, "20000")                       # later change must not alter history
        invoice.refresh_from_db()
        self.assertEqual((invoice.exchange_rate, invoice.total_usd), (Decimal("13000.0000"), Decimal("2.31")))

    def test_payment_without_rate_still_works(self):
        admin = make_user("Admin")
        f, zone = make_facility(); sp = make_space(zone, "1")
        s = sess.register_entry(admin, make_vehicle(), sp)
        payment, invoice = pay.pay_and_close(admin, s, "0")
        self.assertIsNone(payment.amount_usd)


class CurrencyUITests(TestCase):
    def test_everyone_sees_page_only_managers_edit(self):
        for role, can_edit in (("Admin", True), ("Manager", True), ("Operator", False), ("Cashier", False)):
            u = make_user(role); self.client.force_login(u)
            r = self.client.get(reverse("currency"))
            self.assertEqual(r.status_code, 200, role)
            self.assertEqual("حفظ سعر الصرف" in r.content.decode(), can_edit, role)
            code = self.client.post(reverse("currency"), {"rate": "15000"}).status_code
            self.assertEqual(code in (302, 200), can_edit, role)
            if not can_edit:
                self.assertEqual(code, 403)

    def test_set_rate_via_ui_and_visible_to_cashier(self):
        self.client.force_login(make_user("Manager"))
        self.client.post(reverse("currency"), {"rate": "13500", "note": "test"})
        self.client.force_login(make_user("Cashier"))
        body = self.client.get(reverse("dashboard")).content.decode()
        self.assertIn("13,500", body)

    def test_converter_both_directions(self):
        admin = make_user("Admin"); set_rate(admin, "13000"); self.client.force_login(admin)
        r = self.client.get(reverse("currency"), {"amount": "26000", "currency": "SYP"})
        self.assertContains(r, "2.00"); self.assertContains(r, "26,000")
        r = self.client.get(reverse("currency"), {"amount": "2", "currency": "USD"})
        self.assertContains(r, "26,000")

    def test_money_shows_both_currencies_with_full_names(self):
        admin = make_user("Admin"); set_rate(admin, "13000"); self.client.force_login(admin)
        f, zone = make_facility(); sp = make_space(zone, "1")
        sess.register_entry(admin, make_vehicle(), sp)
        body = self.client.get(reverse("pricing_list")).content.decode()
        self.assertIn("ليرة سورية", body); self.assertIn("دولار أمريكي", body)
