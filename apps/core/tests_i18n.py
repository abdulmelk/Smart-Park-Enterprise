import re
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone, translation

from apps.core.testing import make_facility, make_space, make_user, make_vehicle
from apps.currency.services import set_rate
from apps.parksessions import services as sess
from apps.payments import services as pay
from apps.reservations import services as resv

AR = re.compile("[\u0600-\u06FF]")


def visible_text(html):
    """HTML without <script>/<style>, without the native language-name tooltip of the language switch."""
    html = re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S)
    return html.replace('title="العربية"', "")


class LanguageSwitchTests(TestCase):
    def setUp(self):
        self.admin = make_user("Admin")
        self.client.force_login(self.admin)

    def test_default_is_arabic_rtl(self):
        body = self.client.get(reverse("dashboard")).content.decode()
        self.assertIn('lang="ar" dir="rtl"', body)
        self.assertIn("bootstrap.rtl.min.css", body)
        self.assertIn("لوحة التحكم", body)

    def test_switch_to_english_ltr_and_back(self):
        r = self.client.post(reverse("set_language"), {"language": "en", "next": "/"})
        self.assertEqual(r.status_code, 302)
        body = self.client.get(reverse("dashboard")).content.decode()
        self.assertIn('lang="en" dir="ltr"', body)
        self.assertIn("bootstrap.min.css", body)
        self.assertIn("Dashboard", body)
        self.client.post(reverse("set_language"), {"language": "ar", "next": "/"})
        self.assertIn('lang="ar" dir="rtl"', self.client.get(reverse("dashboard")).content.decode())

    def test_login_page_has_switch_and_translates(self):
        self.client.logout()
        self.client.post(reverse("set_language"), {"language": "en", "next": "/login/"})
        body = self.client.get(reverse("login")).content.decode()
        self.assertIn("Username", body)
        self.assertIn('name="language"', body)

    def test_error_messages_follow_language(self):
        with translation.override("en"):
            f, zone = make_facility(); sp = make_space(zone, "1"); v = make_vehicle()
            s = sess.register_entry(self.admin, v, sp)
            sess.request_exit(self.admin, s)
        self.client.post(reverse("set_language"), {"language": "en", "next": "/"})
        r = self.client.post(reverse("session_pay", args=[s.pk]), {"amount": "5"})
        self.assertContains(r, "Incorrect amount")


class EnglishCompletenessTests(TestCase):
    """Every page must render in English without leftover Arabic UI text (user data is English here)."""

    def setUp(self):
        with translation.override("en"):
            self.admin = make_user("Admin")
            set_rate(self.admin, "13000")
            f, zone = make_facility(); self.zone = zone
            sp1, sp2, sp3 = make_space(zone, "1"), make_space(zone, "2"), make_space(zone, "3")
            self.v1, self.v2 = make_vehicle(), make_vehicle()
            now = timezone.now()
            self.paid = sess.register_entry(self.admin, self.v1, sp1, now - timedelta(minutes=130))
            self.payment, self.invoice = pay.pay_and_close(self.admin, self.paid, "30000", now=now)
            self.pending = sess.register_entry(self.admin, self.v2, sp2, now - timedelta(minutes=70))
            sess.request_exit(self.admin, self.pending, now)
            v3 = make_vehicle()
            self.active = sess.register_entry(self.admin, v3, sp3, now - timedelta(minutes=20))
            resv.create_reservation(self.admin, v3.customer, v3, make_space(zone, "4"),
                                    now + timedelta(hours=2), now + timedelta(hours=3), now)
            self.customer = self.v1.customer
        self.client.force_login(self.admin)
        self.client.post(reverse("set_language"), {"language": "en", "next": "/"})

    def pages(self):
        simple = ["dashboard", "audit_log", "facility_list", "facility_create", "level_list", "level_create", "zone_list",
                  "zone_create", "space_list", "space_create", "customer_list", "customer_create", "vehicle_list",
                  "vehicle_create", "pricing_list", "pricing_create", "sessions_active", "sessions_history",
                  "session_entry", "payment_list", "invoice_list", "reservation_list", "reservation_create",
                  "reports_index", "user_list", "user_create", "currency"]
        urls = [reverse(n) for n in simple]
        urls += [reverse("report", args=[s]) for s in ("daily-revenue", "monthly-revenue", "sessions", "current-vehicles",
                                                       "occupancy", "payments", "reservations")]
        urls += [reverse("session_detail", args=[self.active.pk]), reverse("session_exit", args=[self.active.pk]),
                 reverse("session_pay", args=[self.pending.pk]), reverse("invoice_detail", args=[self.invoice.pk]),
                 reverse("customer_detail", args=[self.customer.pk]), reverse("user_password", args=[self.admin.pk]),
                 reverse("currency") + "?amount=26000&currency=SYP", "/does-not-exist/"]
        return urls

    def test_no_arabic_leftovers_in_english(self):
        problems = []
        for url in self.pages():
            r = self.client.get(url)
            self.assertIn(r.status_code, (200, 404), url)
            text = visible_text(r.content.decode())
            for m in AR.finditer(text):
                problems.append((url, text[max(0, m.start() - 40):m.start() + 40].replace("\n", " ")))
                break
        self.maxDiff = None
        self.assertEqual(problems, [])

    def test_money_shows_full_currency_names_in_english(self):
        body = self.client.get(reverse("invoice_detail", args=[self.invoice.pk])).content.decode()
        self.assertIn("Syrian Pounds", body)
        self.assertIn("US Dollars", body)
        self.assertIn("30,000", body)
        self.assertIn("2.31", body)

    def test_403_page_in_english(self):
        self.client.force_login(make_user("Cashier"))
        r = self.client.get(reverse("pricing_list"))
        self.assertContains(r, "Not authorized", status_code=403)
        self.assertEqual(AR.search(visible_text(r.content.decode())), None)

    def test_csv_export_english_headers(self):
        r = self.client.get(reverse("report", args=["payments"]) + "?export=csv")
        text = r.content.decode("utf-8-sig")
        self.assertIn("Reference", text)
        self.assertIn("Syrian Pounds", text)


class NoEscapedMarkupTests(EnglishCompletenessTests):
    """Regression guard: HTML built in Python (buttons, badges, forms) must never show up as escaped text on a page."""
    LEAK = re.compile(r"&lt;/?(a|form|span|button|input|small|bdi|div|i|strong)\b")

    def test_no_arabic_leftovers_in_english(self):      # inherited test is covered by the parent class
        pass

    test_money_shows_full_currency_names_in_english = test_403_page_in_english = test_csv_export_english_headers = lambda self: None

    def test_pages_do_not_leak_escaped_html(self):
        leaks = []
        for lang in ("ar", "en"):
            self.client.post(reverse("set_language"), {"language": lang, "next": "/"})
            for url in self.pages() + [reverse("reservation_list") + "?phase=upcoming", reverse("sessions_active"),
                                       reverse("parking_map"), reverse("sessions_history"), reverse("space_list")]:
                body = self.client.get(url).content.decode()
                m = self.LEAK.search(body)
                if m:
                    leaks.append((lang, url, body[max(0, m.start() - 30):m.start() + 60]))
        self.assertEqual(leaks, [])
